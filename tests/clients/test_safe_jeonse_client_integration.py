"""SafeJeonseClient 통합 테스트.

실제 R-Tech API를 호출하여 소규모단지 시세 조회 동작을 검증한다.
API 키 불필요 (세션 기반), 네트워크 환경에서 실행해야 한다.

실행 방법:
    uv run pytest tests/clients/test_safe_jeonse_client_integration.py -v -s
    uv run pytest tests/clients/test_safe_jeonse_client_integration.py -v -s -m integration
    uv run python tests/clients/test_safe_jeonse_client_integration.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트 설정
# ────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.clients.conftest import (  # noqa: E402
    EnrichedPriceQuery,
    HousingType,
    ResolvedAddress,
)
from app.domains.checklist.utils.price.clients.safe_jeonse_client import (  # noqa: E402
    SafeJeonseClient,
    RTECH_BASE_URL,
    DEFAULT_HEADERS,
)


# ────────────────────────────────────────────
# API 상수
# ────────────────────────────────────────────

RTECH_TIMEOUT = 15.0


# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
async def safe_jeonse_client():
    async with httpx.AsyncClient() as http:
        yield SafeJeonseClient(http)


# ────────────────────────────────────────────
# 통합 테스트
# ────────────────────────────────────────────


@pytest.mark.integration
class TestSafeJeonseClientIntegration:
    """실제 R-Tech API 호출 통합 테스트."""

    @pytest.mark.asyncio
    async def test_health_check(self, safe_jeonse_client):
        """SJ-01: API 가용성 확인."""
        result = await safe_jeonse_client.health_check()
        print(f"\n[health_check] 결과: {result}")
        assert result is True

    @pytest.mark.asyncio
    async def test_get_price_with_known_apt_seq(self, safe_jeonse_client):
        """SJ-02: 알려진 aptSeq로 시세 조회 (정현빌라)."""
        # 정현빌라 aptSeq=12296838 (은평구 불광동)
        price_info = await safe_jeonse_client._get_price("12296838", 77.79)

        print("\n[get_price - 정현빌라(aptSeq=12296838)] 결과:")
        assert price_info is not None, "시세 데이터가 반환되어야 함"
        assert price_info["price"] > 0, "가격이 0보다 커야 함"

        print(
            f"  가격(하한가): {price_info['price']:,}원 ({price_info['price'] / 100_000_000:.2f}억)"
        )
        print(f"  면적: {price_info['raw']['priv_area']}㎡")
        print(f"  하한가: {price_info['raw']['lower_price']}")
        print(f"  상한가: {price_info['raw']['upper_price']}")
        print(f"  세대수: {price_info['raw']['household_cnt']}")

    @pytest.mark.asyncio
    async def test_search_small_house(self, safe_jeonse_client):
        """SJ-03: 키워드로 소규모단지 검색 (지역 검색)."""
        # 참고: 이 API는 건물명이 아닌 지역(법정동) 검색용
        result = await safe_jeonse_client._search_small_house("불광동")
        print(f"\n[search_small_house - '불광동'] 결과: {len(result)}개")
        if result:
            for item in result[:3]:
                # 실제 응답 키: KEY_WORD, TYPE, SEQ 등
                print(
                    f"  {item.get('KEY_WORD') or item.get('APT_NAME')} (TYPE: {item.get('TYPE')})"
                )
        # 검색 결과가 있거나 없을 수 있음 (API 상태에 따라)

    @pytest.mark.asyncio
    async def test_get_building_info_with_known_apt_seq(self, safe_jeonse_client):
        """SJ-04: 알려진 aptSeq로 건물 정보 조회."""
        info = await safe_jeonse_client.get_building_info("12296838")

        print("\n[get_building_info - 정현빌라] 결과:")
        if info:
            print(f"  건물명: {info.get('APT_NAME')}")
            print(f"  주소: {info.get('ADDR')}")
            print(f"  준공년도: {info.get('BUILD_YEAR')}")
            print(f"  세대수: {info.get('HOUSEHOLD_CNT')}")
            print(f"  층수: {info.get('FLOOR_CNT')}")
        else:
            print("  건물 정보 없음")

    @pytest.mark.asyncio
    async def test_get_dong_list_with_known_apt_seq(self, safe_jeonse_client):
        """SJ-05: 알려진 aptSeq로 동 목록 조회."""
        dong_list = await safe_jeonse_client.get_dong_list("12296838")

        print(f"\n[get_dong_list - 정현빌라] 결과: {len(dong_list)}개")
        for dong in dong_list:
            print(f"  {dong}")

    @pytest.mark.asyncio
    async def test_get_price_multiple_areas(self, safe_jeonse_client):
        """SJ-06: 여러 면적대 시세 조회."""
        test_cases = [
            ("12296838", 59.94, "정현빌라 59.94㎡"),
            ("12296838", 73.59, "정현빌라 73.59㎡"),
            ("12296838", 77.79, "정현빌라 77.79㎡"),
        ]

        print("\n[여러 면적대 시세 조회]")
        for apt_seq, area, name in test_cases:
            price_info = await safe_jeonse_client._get_price(apt_seq, area)
            if price_info:
                print(f"  {name}: {price_info['price']:,}원")
            else:
                print(f"  {name}: 시세 없음")

    @pytest.mark.asyncio
    async def test_do_fetch_with_bjdong_code(self, safe_jeonse_client):
        """SJ-07: 법정동코드로 전체 흐름 테스트.

        참고: 현재 R-Tech API는 법정동코드만으로 소규모단지 목록을 반환하지 않음.
        지도 기반 좌표 검색이 필요하여, 이 테스트는 None 반환이 정상.
        """
        address = ResolvedAddress(
            bjdong_code="1138010800",
            sigungu_code="11380",
            bjdong="불광동",
            building_name="",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.ROWHOUSE,
            exclusive_area=60.0,
        )

        result = await safe_jeonse_client._do_fetch(query)

        print("\n[do_fetch - 법정동코드] 결과:")
        if result:
            print(f"  source: {result.source}")
            print(f"  price: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  price_type: {result.price_type}")
        else:
            print("  결과 없음 (R-Tech API는 좌표 기반 조회 필요)")


@pytest.mark.integration
class TestSafeJeonseApiResponseStructure:
    """R-Tech 소규모단지 API 응답 구조 검증."""

    @pytest.mark.asyncio
    async def test_price_area_list_response_keys(self):
        """SJ-08: 면적별 시세 API 응답 키 확인 (알려진 aptSeq 사용)."""
        async with httpx.AsyncClient() as http:
            await http.get(f"{RTECH_BASE_URL}/land/landMap.do", timeout=15.0)

            # 정현빌라 aptSeq로 시세 조회
            resp = await http.post(
                f"{RTECH_BASE_URL}/smallComplex/getMpPriceAreaList.do",
                data={"aptSeq": "12296838"},
                headers=DEFAULT_HEADERS,
                timeout=15.0,
            )
            data = resp.json()

        print("\n[면적별 시세 API 응답 구조]")
        print(f"  응답 타입: {type(data)}")
        print(f"  개수: {len(data) if isinstance(data, list) else 'N/A'}")
        if isinstance(data, list) and data:
            print(f"  첫 번째 항목 키: {list(data[0].keys())}")
            print(f"  첫 번째 항목: {data[0]}")

            # 실제 API 응답 키 확인
            expected_keys = [
                "PRIV_AREA",
                "MASTER_UPPER_PRICE",
                "MASTER_LOWER_PRICE",
                "PYONG_CNT",
                "SEQ",
            ]
            for key in expected_keys:
                assert key in data[0], f"필수 키 '{key}'가 없음"

    @pytest.mark.asyncio
    async def test_building_info_response_keys(self):
        """SJ-09: 건물 정보 API 응답 키 확인."""
        async with httpx.AsyncClient() as http:
            await http.get(f"{RTECH_BASE_URL}/land/landMap.do", timeout=15.0)

            resp = await http.post(
                f"{RTECH_BASE_URL}/smallComplex/getMPInfo.do",
                data={"aptSeq": "12296838"},
                headers=DEFAULT_HEADERS,
                timeout=15.0,
            )
            data = resp.json()

        print("\n[건물 정보 API 응답 구조]")
        print(f"  응답 타입: {type(data)}")
        if data:
            print(
                f"  응답 키: {list(data.keys()) if isinstance(data, dict) else 'N/A'}"
            )
            print(f"  응답: {data}")


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio

    async def main():
        print("=" * 60)
        print("SafeJeonseClient 통합 테스트")
        print("=" * 60)

        async with httpx.AsyncClient() as http:
            client = SafeJeonseClient(http)

            # 1. Health check
            print("\n[1] Health Check")
            healthy = await client.health_check()
            print(f"  결과: {'OK' if healthy else 'FAIL'}")

            if not healthy:
                print("  R-Tech API에 접근할 수 없습니다.")
                return

            # 2. 정현빌라 시세 조회 (알려진 aptSeq)
            print("\n[2] 정현빌라 시세 조회 (aptSeq=12296838)")
            price_info = await client._get_price("12296838", 77.79)
            if price_info:
                print(
                    f"  가격(하한가): {price_info['price']:,}원 ({price_info['price'] / 100_000_000:.2f}억)"
                )
                print(f"  면적: {price_info['raw']['priv_area']}㎡")
                print(f"  하한가: {price_info['raw']['lower_price']}")
                print(f"  상한가: {price_info['raw']['upper_price']}")
            else:
                print("  시세 데이터 없음")

            # 3. 건물 정보 조회
            print("\n[3] 정현빌라 건물 정보 조회")
            info = await client.get_building_info("12296838")
            if info:
                print(f"  건물명: {info.get('APT_NAME')}")
                print(f"  주소: {info.get('ADDR')}")
                print(f"  준공년도: {info.get('BUILD_YEAR')}")
            else:
                print("  건물 정보 없음")

            # 4. 여러 면적대 시세 조회
            print("\n[4] 여러 면적대 시세 조회")
            for area in [59.94, 73.59, 77.79]:
                price_info = await client._get_price("12296838", area)
                if price_info:
                    print(f"  {area}㎡: {price_info['price']:,}원")

            # 5. 지역 검색 (참고용)
            print("\n[5] 지역 검색 (불광동)")
            search_result = await client._search_small_house("불광동")
            print(f"  결과: {len(search_result)}개")
            if search_result:
                for item in search_result[:3]:
                    print(f"    {item.get('KEY_WORD') or item.get('DONG')}")

        print("\n" + "=" * 60)
        print("테스트 완료")
        print("=" * 60)

    asyncio.run(main())
