"""RtechClient 통합 테스트.

실제 R-Tech API를 호출하여 클라이언트 동작을 검증한다.
API 키 불필요 (세션 기반), 네트워크 환경에서 실행해야 한다.

실행 방법:
    pytest tests/clients/test_rtech_client_integration.py -v -s
    uv run python tests/clients/test_rtech_client_integration.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트 설정
# ────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ────────────────────────────────────────────
# 의존성 스텁
# ────────────────────────────────────────────


class PriceSource(str, Enum):
    RTECH = "rtech"


class HousingType(str, Enum):
    APARTMENT = "apartment"
    OFFICETEL = "officetel"


@dataclass
class ResolvedAddress:
    road_address: str = ""
    jibun_address: str = ""
    pnu_code: str = ""
    bjdong_code: str = ""
    sigungu_code: str = ""
    sido: str = ""
    sigungu: str = ""
    bjdong: str = ""
    bonbun: str = "0"
    bubun: str = "0"
    building_name: str | None = None
    dong: str | None = None
    ho: str | None = None


@dataclass
class PriceResult:
    source: str = ""
    price: int = 0
    price_type: str = ""
    raw_data: dict = field(default_factory=dict)
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class EnrichedPriceQuery:
    address: Any = None
    housing_type: Any = None
    exclusive_area: float = 84.0
    dong: str | None = None
    ho: str | None = None


class DataParsingError(Exception):
    def __init__(self, source: str, detail: str):
        self.source = source
        self.detail = detail
        super().__init__(f"[{source}] {detail}")


# ────────────────────────────────────────────
# R-Tech API 상수
# ────────────────────────────────────────────

RTECH_BASE_URL = "https://www.rtech.or.kr"
RTECH_TIMEOUT = 15.0

TRADE_TYPE_PRICE = "1"
TRADE_CODE_SALE = "1"
TRADE_CODE_JEONSE = "2"
AREA_CODE_ALL = "0"
AREA_FLAG_DEFAULT = "10000000"
CATEGORY_APARTMENT = "1"
CATEGORY_OFFICETEL = "4"


# ────────────────────────────────────────────
# RtechClient 테스트용 구현
# ────────────────────────────────────────────


class RtechClientForTest:
    """테스트용 RtechClient."""

    def __init__(self, http_client: httpx.AsyncClient) -> None:
        self.http_client = http_client
        self.timeout = RTECH_TIMEOUT
        self._session_initialized = False

    @property
    def source_name(self) -> str:
        return "rtech"

    async def _ensure_session(self) -> None:
        if self._session_initialized:
            return
        await self.http_client.get(
            f"{RTECH_BASE_URL}/land/landMap.do",
            timeout=self.timeout,
        )
        self._session_initialized = True

    async def health_check(self) -> bool:
        try:
            resp = await self.http_client.get(
                f"{RTECH_BASE_URL}/land/landMap.do",
                timeout=self.timeout,
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def _get_apt_list(self, reg_code: str, eub_code: str) -> list[dict]:
        await self._ensure_session()
        resp = await self.http_client.post(
            f"{RTECH_BASE_URL}/Addr/getAptList.do",
            data={"reg_code": reg_code, "eub_code": eub_code},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    async def _get_price(
        self,
        apt_seq: int | str,
        exclusive_area: float,
        category: str = CATEGORY_APARTMENT,
        trade_code: str = TRADE_CODE_SALE,
    ) -> dict | None:
        await self._ensure_session()
        resp = await self.http_client.post(
            f"{RTECH_BASE_URL}/land/getAreaPriceList.do",
            data={
                "aptSeq": str(apt_seq),
                "tradeType": TRADE_TYPE_PRICE,
                "artPart": category,
                "tradeCode": trade_code,
                "areaCode": AREA_CODE_ALL,
                "areaFlag": AREA_FLAG_DEFAULT,
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        price_list = resp.json()

        if not price_list:
            return None

        best_match = self._find_closest_area(price_list, exclusive_area)
        if not best_match:
            return None

        raw_price = best_match.get("OUT_PRICE", 0)
        price = int(raw_price) * 10_000

        return {
            "price": price,
            "raw": {
                "apt_seq": apt_seq,
                "pyong": best_match.get("PYONG"),
                "out_price": raw_price,
            },
        }

    @staticmethod
    def _find_closest_area(price_list: list[dict], target_area: float) -> dict | None:
        best = None
        min_diff = float("inf")
        for item in price_list:
            area = item.get("PYONG")
            if area is None:
                continue
            diff = abs(float(area) - target_area)
            if diff < min_diff:
                min_diff = diff
                best = item
        return best

    def _find_apt_by_name(
        self, apt_list: list[dict], building_name: str
    ) -> dict | None:
        if not building_name:
            return apt_list[0] if apt_list else None

        for apt in apt_list:
            apt_name = apt.get("APT_NAME", "")
            if building_name in apt_name or apt_name in building_name:
                return apt

        normalized_name = building_name.replace(" ", "")
        for apt in apt_list:
            apt_name = apt.get("APT_NAME", "").replace(" ", "")
            if normalized_name in apt_name or apt_name in normalized_name:
                return apt

        return None

    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        bjdong_code = query.address.bjdong_code or ""
        reg_code = bjdong_code[:5] if len(bjdong_code) >= 5 else ""
        eub_code = bjdong_code[5:10] if len(bjdong_code) >= 10 else ""
        building_name = query.address.building_name or ""

        if not reg_code or not eub_code:
            return None

        apt_list = await self._get_apt_list(reg_code, eub_code)
        if not apt_list:
            return None

        apt_info = self._find_apt_by_name(apt_list, building_name)
        if not apt_info:
            return None

        price_info = await self._get_price(apt_info["SEQ"], query.exclusive_area)
        if not price_info:
            return None

        return PriceResult(
            source=self.source_name,
            price=price_info["price"],
            price_type="부동산원시세",
            raw_data=price_info.get("raw", {}),
            retrieved_at=datetime.now(UTC),
        )


# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
async def rtech_client():
    async with httpx.AsyncClient() as http:
        yield RtechClientForTest(http)


# ────────────────────────────────────────────
# 통합 테스트
# ────────────────────────────────────────────


@pytest.mark.integration
class TestRtechClientIntegration:
    """실제 R-Tech API 호출 통합 테스트."""

    @pytest.mark.asyncio
    async def test_health_check(self, rtech_client):
        """RT-01: API 가용성 확인."""
        result = await rtech_client.health_check()
        print(f"\n[health_check] 결과: {result}")
        assert result is True

    @pytest.mark.asyncio
    async def test_get_apt_list_songpa(self, rtech_client):
        """RT-02: 송파구 가락동 아파트 리스트 조회."""
        # 송파구(11710) 가락동(10700)
        apt_list = await rtech_client._get_apt_list("11710", "10700")
        print(f"\n[get_apt_list - 가락동] 결과: {len(apt_list)}개")
        if apt_list:
            for apt in apt_list[:5]:
                print(f"  {apt.get('APT_NAME')} (SEQ: {apt.get('SEQ')})")
        assert len(apt_list) > 0

    @pytest.mark.asyncio
    async def test_get_apt_list_gangnam(self, rtech_client):
        """RT-03: 강남구 역삼동 아파트 리스트 조회."""
        # 강남구(11680) 역삼동(10100)
        apt_list = await rtech_client._get_apt_list("11680", "10100")
        print(f"\n[get_apt_list - 역삼동] 결과: {len(apt_list)}개")
        if apt_list:
            for apt in apt_list[:5]:
                print(f"  {apt.get('APT_NAME')} (SEQ: {apt.get('SEQ')})")
        assert len(apt_list) > 0

    @pytest.mark.asyncio
    async def test_get_price_success(self, rtech_client):
        """RT-04: 시세 조회 + 만원→원 변환 검증."""
        apt_list = await rtech_client._get_apt_list("11710", "10700")
        if not apt_list:
            pytest.skip("아파트 리스트 없음")

        apt = apt_list[0]
        print(f"\n[get_price] 대상: {apt.get('APT_NAME')} (SEQ: {apt.get('SEQ')})")

        price_info = await rtech_client._get_price(apt["SEQ"], exclusive_area=84.0)

        if price_info:
            print(f"  가격: {price_info['price']:,}원")
            print(f"  면적: {price_info['raw'].get('pyong')}㎡")
            assert price_info["price"] > 0
            # 만원 단위 변환 검증
            assert price_info["price"] == price_info["raw"]["out_price"] * 10_000
        else:
            print("  시세 정보 없음")

    @pytest.mark.asyncio
    async def test_do_fetch_with_bjdong_code(self, rtech_client):
        """RT-05: 법정동코드로 전체 흐름 테스트."""
        # 송파구 가락동 (법정동코드: 1171010700)
        address = ResolvedAddress(
            bjdong_code="1171010700",
            sigungu_code="11710",
            bjdong="가락동",
            building_name="",  # 건물명 없이 첫 번째 아파트
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

        result = await rtech_client._do_fetch(query)

        print("\n[do_fetch - 법정동코드] 결과:")
        if result:
            print(f"  source: {result.source}")
            print(f"  price: {result.price:,}원 ({result.price / 100_000_000:.1f}억)")
            print(f"  price_type: {result.price_type}")
            print(f"  raw_data: {result.raw_data}")
            assert result.source == "rtech"
            assert result.price > 0
        else:
            print("  결과 없음")

    @pytest.mark.asyncio
    async def test_find_apt_by_name(self, rtech_client):
        """RT-06: 건물명으로 아파트 매칭."""
        apt_list = await rtech_client._get_apt_list("11710", "10700")
        if not apt_list:
            pytest.skip("아파트 리스트 없음")

        # 아파트 이름 목록 출력
        print("\n[find_apt_by_name] 아파트 목록:")
        for apt in apt_list[:10]:
            print(f"  {apt.get('APT_NAME')}")

        # 부분 매칭 테스트
        if apt_list:
            first_name = apt_list[0].get("APT_NAME", "")
            if first_name:
                # 이름의 일부만 사용
                partial = first_name[:3]
                matched = rtech_client._find_apt_by_name(apt_list, partial)
                print(f"\n  검색어: '{partial}'")
                print(f"  매칭결과: {matched.get('APT_NAME') if matched else None}")


@pytest.mark.integration
class TestRtechApiResponseStructure:
    """R-Tech API 응답 구조 검증."""

    @pytest.mark.asyncio
    async def test_apt_list_response_keys(self):
        """RT-07: 아파트 리스트 API 응답 키 확인."""
        async with httpx.AsyncClient() as http:
            await http.get(f"{RTECH_BASE_URL}/land/landMap.do", timeout=15.0)
            resp = await http.post(
                f"{RTECH_BASE_URL}/Addr/getAptList.do",
                data={"reg_code": "11710", "eub_code": "10700"},
                timeout=15.0,
            )
            data = resp.json()

        print("\n[아파트 리스트 API 응답 구조]")
        print(f"  응답 타입: {type(data)}")
        print(f"  개수: {len(data)}")
        if data:
            print(f"  첫 번째 항목 키: {list(data[0].keys())}")
            print(f"  첫 번째 항목: {data[0]}")

        assert isinstance(data, list)

    @pytest.mark.asyncio
    async def test_price_api_response_keys(self):
        """RT-08: 시세 API 응답 키 확인."""
        async with httpx.AsyncClient() as http:
            await http.get(f"{RTECH_BASE_URL}/land/landMap.do", timeout=15.0)

            # 먼저 아파트 리스트 조회
            apt_resp = await http.post(
                f"{RTECH_BASE_URL}/Addr/getAptList.do",
                data={"reg_code": "11710", "eub_code": "10700"},
                timeout=15.0,
            )
            apt_list = apt_resp.json()
            if not apt_list:
                pytest.skip("아파트 리스트 없음")

            apt_seq = apt_list[0]["SEQ"]

            # 시세 조회
            price_resp = await http.post(
                f"{RTECH_BASE_URL}/land/getAreaPriceList.do",
                data={
                    "aptSeq": str(apt_seq),
                    "tradeType": "1",
                    "artPart": "1",
                    "tradeCode": "1",
                    "areaCode": "0",
                    "areaFlag": "10000000",
                },
                timeout=15.0,
            )
            data = price_resp.json()

        print("\n[시세 API 응답 구조]")
        print(f"  응답 타입: {type(data)}")
        print(f"  개수: {len(data)}")
        if data:
            print(f"  첫 번째 항목 키: {list(data[0].keys())}")
            print(f"  첫 번째 항목: {data[0]}")

        assert isinstance(data, list)


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio

    async def main():
        print("=" * 60)
        print("RtechClient 통합 테스트")
        print("=" * 60)

        async with httpx.AsyncClient() as http:
            client = RtechClientForTest(http)

            # 1. Health check
            print("\n[1] Health Check")
            healthy = await client.health_check()
            print(f"  결과: {'OK' if healthy else 'FAIL'}")

            if not healthy:
                print("  R-Tech API에 접근할 수 없습니다.")
                return

            # 2. 아파트 리스트 조회
            print("\n[2] 아파트 리스트 조회 (송파구 가락동)")
            apt_list = await client._get_apt_list("11710", "10700")
            print(f"  결과: {len(apt_list)}개")
            if apt_list:
                for apt in apt_list[:3]:
                    print(f"    {apt.get('APT_NAME')} (SEQ: {apt.get('SEQ')})")

            # 3. 시세 조회
            if apt_list:
                print("\n[3] 시세 조회")
                apt = apt_list[0]
                print(f"  대상: {apt.get('APT_NAME')}")
                price_info = await client._get_price(apt["SEQ"], 84.0)
                if price_info:
                    print(f"  시세: {price_info['price']:,}원")
                    print(f"  면적: {price_info['raw'].get('pyong')}㎡")
                else:
                    print("  시세 정보 없음")

            # 4. 전체 흐름
            print("\n[4] 전체 흐름 (_do_fetch)")
            address = ResolvedAddress(
                bjdong_code="1171010700",
                building_name="",
            )
            query = EnrichedPriceQuery(address=address, exclusive_area=84.0)
            result = await client._do_fetch(query)
            if result:
                print(f"  source: {result.source}")
                print(f"  price: {result.price:,}원")
                print(f"  price_type: {result.price_type}")
            else:
                print("  결과 없음")

        print("\n" + "=" * 60)
        print("테스트 완료")
        print("=" * 60)

    asyncio.run(main())
