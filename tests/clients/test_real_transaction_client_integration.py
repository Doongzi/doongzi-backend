"""RealTransactionClient 통합 테스트.

실제 국토교통부 실거래가 공개 API를 호출하여 클라이언트 동작을 검증한다.
API 키 필요 (공공데이터포털에서 발급), .env.local에 APART_MARKET_PRICE_API_KEY 설정 필요.

실행 방법:
    pytest tests/clients/test_real_transaction_client_integration.py -v -s
    uv run python tests/clients/test_real_transaction_client_integration.py
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트 설정
# ────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv  # noqa: E402

# .env.local 로드 (override=True로 기존 환경변수 덮어쓰기)
_env_path = PROJECT_ROOT / ".env.local"
if _env_path.exists():
    load_dotenv(_env_path, override=True)
else:
    # .env도 시도
    load_dotenv(PROJECT_ROOT / ".env", override=True)

# ────────────────────────────────────────────
# 의존성 스텁
# ────────────────────────────────────────────


class PriceSource(str, Enum):
    REAL_TRANSACTION = "real_transaction"


class HousingType(str, Enum):
    APARTMENT = "apartment"
    OFFICETEL = "officetel"
    ROWHOUSE = "rowhouse"
    DETACHED = "detached"
    MULTI_FAMILY = "multi_family"
    MULTI_UNIT = "multi_unit"
    SENIOR_WELFARE = "senior_welfare"


@dataclass
class PriceResult:
    source: str = ""
    price: int = 0
    price_type: str = ""
    raw_data: dict = field(default_factory=dict)
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))


# ────────────────────────────────────────────
# 실거래가 API 상수
# ────────────────────────────────────────────

API_KEY = os.getenv("APART_MARKET_PRICE_API_KEY", "")

API_ENDPOINTS = {
    "apartment": "http://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade",
    "officetel": "http://apis.data.go.kr/1613000/RTMSDataSvcNrgTrade/getRTMSDataSvcNrgTrade",
    "rowhouse": "http://apis.data.go.kr/1613000/RTMSDataSvcRHTrade/getRTMSDataSvcRHTrade",
    "detached": "http://apis.data.go.kr/1613000/RTMSDataSvcSHTrade/getRTMSDataSvcSHTrade",
}

REAL_TX_TIMEOUT = 15.0


# ────────────────────────────────────────────
# RealTransactionClient 테스트용 구현
# ────────────────────────────────────────────


class RealTransactionClientForTest:
    """테스트용 RealTransactionClient."""

    def __init__(self, http_client: httpx.AsyncClient, api_key: str = "") -> None:
        self.http_client = http_client
        self.api_key = api_key
        self.timeout = REAL_TX_TIMEOUT

    @property
    def source_name(self) -> str:
        return "real_transaction"

    async def health_check(self) -> bool:
        """API 가용성 확인."""
        try:
            full_url = (
                f"{API_ENDPOINTS['apartment']}"
                f"?serviceKey={self.api_key}"
                f"&LAWD_CD=11680"
                f"&DEAL_YMD=202602"
                f"&numOfRows=1"
                f"&_type=json"
            )
            resp = await self.http_client.get(full_url, timeout=self.timeout)
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def fetch_raw(
        self,
        api_url: str,
        sigungu_code: str,
        deal_ymd: str,
        num_of_rows: int = 10,
    ) -> dict:
        """Raw API 응답 반환 (필터링 없음)."""
        full_url = (
            f"{api_url}"
            f"?serviceKey={self.api_key}"
            f"&LAWD_CD={sigungu_code}"
            f"&DEAL_YMD={deal_ymd}"
            f"&pageNo=1"
            f"&numOfRows={num_of_rows}"
            f"&_type=json"
        )
        resp = await self.http_client.get(full_url, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    async def fetch_first_item(
        self,
        api_url: str,
        sigungu_code: str,
        deal_ymd: str,
    ) -> PriceResult | None:
        """첫 번째 거래 항목 반환 (필터링 없음, 데이터 존재 확인용)."""
        data = await self.fetch_raw(api_url, sigungu_code, deal_ymd, num_of_rows=1)

        items_wrapper = data.get("response", {}).get("body", {}).get("items", {})
        if not items_wrapper or isinstance(items_wrapper, str):
            return None

        items = items_wrapper.get("item", [])
        if not items:
            return None
        if isinstance(items, dict):
            items = [items]

        item = items[0]
        price = self._extract_price(item)
        if price is None:
            return None

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="실거래가",
            raw_data={
                "deal_ymd": deal_ymd,
                "deal_amount": item.get("거래금액") or item.get("dealAmount"),
                # 면적: 전용면적 > 건물면적 > 연면적 순서로 확인
                "exclusive_area": (
                    item.get("전용면적")
                    or item.get("excluUseAr")
                    or item.get("buildingAr")
                    or item.get("totalFloorAr")
                ),
                # 아파트/연립다세대 명칭
                "apt_name": item.get("아파트") or item.get("aptNm"),
                "mhouse_nm": item.get("연립다세대") or item.get("mhouseNm"),
                # 지번 및 법정동
                "jibun": item.get("지번") or item.get("jibun"),
                "umd_nm": item.get("법정동") or item.get("umdNm"),
                # 오피스텔용 필드
                "building_type": item.get("buildingType"),
                "building_use": item.get("buildingUse"),
                # 단독/다가구용 필드
                "house_type": item.get("주택유형") or item.get("houseType"),
                "plottage_ar": item.get("대지면적") or item.get("plottageAr"),
            },
            retrieved_at=datetime.now(UTC),
        )

    @staticmethod
    def _extract_price(item: dict) -> int | None:
        """거래금액을 원 단위로 추출."""
        raw = item.get("거래금액") or item.get("dealAmount")
        if raw is None:
            return None
        try:
            cleaned = str(raw).replace(",", "").strip()
            return int(cleaned) * 10_000
        except (ValueError, TypeError):
            return None


# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
async def real_tx_client():
    async with httpx.AsyncClient() as http:
        yield RealTransactionClientForTest(http, api_key=API_KEY)


# ────────────────────────────────────────────
# 통합 테스트: 기본 API 호출
# ────────────────────────────────────────────


@pytest.mark.integration
class TestRealTransactionClientIntegration:
    """실제 API 호출 통합 테스트."""

    @pytest.mark.asyncio
    async def test_health_check(self, real_tx_client):
        """RT-01: API 가용성 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        result = await real_tx_client.health_check()
        print(f"\n[health_check] 결과: {result}")
        assert result is True

    @pytest.mark.asyncio
    async def test_apartment_api_returns_data(self, real_tx_client):
        """RT-02: 아파트 API가 실제 데이터를 반환하는지 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        result = await real_tx_client.fetch_first_item(
            api_url=API_ENDPOINTS["apartment"],
            sigungu_code="11680",
            deal_ymd="202602",
        )

        print("\n[아파트 API - 강남구]")
        assert result is not None, "데이터가 반환되어야 함"
        assert result.price > 0, "가격이 0보다 커야 함"

        print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
        print(f"  아파트: {result.raw_data.get('apt_name')}")
        print(f"  지번: {result.raw_data.get('jibun')}")
        print(f"  법정동: {result.raw_data.get('umd_nm')}")
        print(f"  전용면적: {result.raw_data.get('exclusive_area')}㎡")

    @pytest.mark.asyncio
    async def test_officetel_api_returns_data(self, real_tx_client):
        """RT-03: 오피스텔(상업업무용) API가 실제 데이터를 반환하는지 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        result = await real_tx_client.fetch_first_item(
            api_url=API_ENDPOINTS["officetel"],
            sigungu_code="11680",
            deal_ymd="202602",
        )

        print("\n[오피스텔 API - 강남구]")
        assert result is not None, "데이터가 반환되어야 함"
        assert result.price > 0, "가격이 0보다 커야 함"

        print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
        print(f"  지번: {result.raw_data.get('jibun')}")
        print(f"  법정동: {result.raw_data.get('umd_nm')}")
        print(f"  건물면적: {result.raw_data.get('exclusive_area')}㎡")
        print(f"  건물유형: {result.raw_data.get('building_type')}")
        print(f"  건물주용도: {result.raw_data.get('building_use')}")

    @pytest.mark.asyncio
    async def test_multiple_regions_apartment(self, real_tx_client):
        """RT-04: 여러 지역 아파트 조회."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        regions = [("11680", "강남구"), ("11650", "서초구"), ("11440", "마포구")]

        print("\n[여러 지역 아파트 조회]")
        for sigungu_code, name in regions:
            result = await real_tx_client.fetch_first_item(
                api_url=API_ENDPOINTS["apartment"],
                sigungu_code=sigungu_code,
                deal_ymd="202602",
            )
            if result:
                print(
                    f"  {name}: {result.price:,}원 ({result.raw_data.get('apt_name')})"
                )
                assert result.price > 0
            else:
                print(f"  {name}: 데이터 없음")

    @pytest.mark.asyncio
    async def test_multiple_regions_officetel(self, real_tx_client):
        """RT-05: 여러 지역 오피스텔 조회."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        regions = [("11680", "강남구"), ("11650", "서초구"), ("11440", "마포구")]

        print("\n[여러 지역 오피스텔 조회]")
        for sigungu_code, name in regions:
            result = await real_tx_client.fetch_first_item(
                api_url=API_ENDPOINTS["officetel"],
                sigungu_code=sigungu_code,
                deal_ymd="202602",
            )
            if result:
                print(
                    f"  {name}: {result.price:,}원 (건물면적 {result.raw_data.get('exclusive_area')}㎡)"
                )
                assert result.price > 0
            else:
                print(f"  {name}: 데이터 없음")


# ────────────────────────────────────────────
# 통합 테스트: API 응답 구조 검증
# ────────────────────────────────────────────


@pytest.mark.integration
class TestRealTransactionApiResponseStructure:
    """API 응답 구조 검증."""

    @pytest.mark.asyncio
    async def test_apartment_response_structure(self, real_tx_client):
        """RT-06: 아파트 API 응답 구조 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        data = await real_tx_client.fetch_raw(
            api_url=API_ENDPOINTS["apartment"],
            sigungu_code="11680",
            deal_ymd="202602",
            num_of_rows=3,
        )

        print("\n[아파트 API 응답 구조]")
        header = data.get("response", {}).get("header", {})
        body = data.get("response", {}).get("body", {})

        assert header.get("resultCode") == "000"
        print(f"  resultCode: {header.get('resultCode')}")
        print(f"  totalCount: {body.get('totalCount')}")

        items = body.get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]

        assert len(items) > 0
        print(f"  응답 키: {list(items[0].keys())}")

    @pytest.mark.asyncio
    async def test_officetel_response_structure(self, real_tx_client):
        """RT-07: 오피스텔 API 응답 구조 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        data = await real_tx_client.fetch_raw(
            api_url=API_ENDPOINTS["officetel"],
            sigungu_code="11680",
            deal_ymd="202602",
            num_of_rows=3,
        )

        print("\n[오피스텔 API 응답 구조]")
        header = data.get("response", {}).get("header", {})
        body = data.get("response", {}).get("body", {})

        assert header.get("resultCode") == "000"
        print(f"  resultCode: {header.get('resultCode')}")
        print(f"  totalCount: {body.get('totalCount')}")

        items = body.get("items", {}).get("item", [])
        if isinstance(items, dict):
            items = [items]

        assert len(items) > 0
        print(f"  응답 키: {list(items[0].keys())}")

        # 오피스텔 필수 키 확인
        required_keys = ["jibun", "dealAmount", "buildingAr", "buildingType"]
        for key in required_keys:
            assert key in items[0], f"필수 키 '{key}'가 없음"

    @pytest.mark.asyncio
    async def test_rowhouse_response_structure(self, real_tx_client):
        """RT-08: 연립다세대 API 응답 구조 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        data = await real_tx_client.fetch_raw(
            api_url=API_ENDPOINTS["rowhouse"],
            sigungu_code="11110",  # 종로구
            deal_ymd="202602",
            num_of_rows=3,
        )

        print("\n[연립다세대 API 응답 구조]")
        header = data.get("response", {}).get("header", {})
        body = data.get("response", {}).get("body", {})

        assert header.get("resultCode") == "000"
        print(f"  resultCode: {header.get('resultCode')}")
        print(f"  totalCount: {body.get('totalCount')}")

        items = body.get("items", {}).get("item", [])
        if not items:
            print("  데이터 없음 - 해당 기간 거래 내역 없음")
            return

        if isinstance(items, dict):
            items = [items]

        assert len(items) > 0
        print(f"  응답 키: {list(items[0].keys())}")

        # 연립다세대 필수 키 확인
        required_keys = ["jibun", "dealAmount", "excluUseAr", "mhouseNm"]
        for key in required_keys:
            assert key in items[0], f"필수 키 '{key}'가 없음"

    @pytest.mark.asyncio
    async def test_detached_response_structure(self, real_tx_client):
        """RT-09: 단독/다가구 API 응답 구조 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        data = await real_tx_client.fetch_raw(
            api_url=API_ENDPOINTS["detached"],
            sigungu_code="11110",  # 종로구
            deal_ymd="202602",
            num_of_rows=3,
        )

        print("\n[단독/다가구 API 응답 구조]")
        header = data.get("response", {}).get("header", {})
        body = data.get("response", {}).get("body", {})

        assert header.get("resultCode") == "000"
        print(f"  resultCode: {header.get('resultCode')}")
        print(f"  totalCount: {body.get('totalCount')}")

        items = body.get("items", {}).get("item", [])
        if not items:
            print("  데이터 없음 - 해당 기간 거래 내역 없음")
            return

        if isinstance(items, dict):
            items = [items]

        assert len(items) > 0
        print(f"  응답 키: {list(items[0].keys())}")

        # 단독/다가구 필수 키 확인 (전용면적 대신 연면적 사용)
        required_keys = ["jibun", "dealAmount", "totalFloorAr", "houseType"]
        for key in required_keys:
            assert key in items[0], f"필수 키 '{key}'가 없음"


# ────────────────────────────────────────────
# 통합 테스트: 연립다세대/단독다가구 데이터 조회
# ────────────────────────────────────────────


@pytest.mark.integration
class TestRealTransactionRowhouseDetached:
    """연립다세대/단독다가구 API 통합 테스트."""

    @pytest.mark.asyncio
    async def test_rowhouse_api_returns_data(self, real_tx_client):
        """RT-10: 연립다세대 API가 실제 데이터를 반환하는지 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        result = await real_tx_client.fetch_first_item(
            api_url=API_ENDPOINTS["rowhouse"],
            sigungu_code="11110",  # 종로구
            deal_ymd="202602",
        )

        print("\n[연립다세대 API - 종로구]")
        if result is None:
            print("  데이터 없음 - 해당 기간 거래 내역 없음")
            return

        assert result.price > 0, "가격이 0보다 커야 함"
        print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
        print(f"  단지명: {result.raw_data.get('mhouse_nm')}")
        print(f"  지번: {result.raw_data.get('jibun')}")
        print(f"  전용면적: {result.raw_data.get('exclusive_area')}㎡")
        print(f"  주택유형: {result.raw_data.get('house_type')}")

    @pytest.mark.asyncio
    async def test_detached_api_returns_data(self, real_tx_client):
        """RT-11: 단독/다가구 API가 실제 데이터를 반환하는지 확인."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        result = await real_tx_client.fetch_first_item(
            api_url=API_ENDPOINTS["detached"],
            sigungu_code="11110",  # 종로구
            deal_ymd="202602",
        )

        print("\n[단독/다가구 API - 종로구]")
        if result is None:
            print("  데이터 없음 - 해당 기간 거래 내역 없음")
            return

        assert result.price > 0, "가격이 0보다 커야 함"
        print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
        print(f"  지번: {result.raw_data.get('jibun')}")
        print(f"  연면적: {result.raw_data.get('exclusive_area')}㎡")
        print(f"  대지면적: {result.raw_data.get('plottage_ar')}㎡")
        print(f"  주택유형: {result.raw_data.get('house_type')}")

    @pytest.mark.asyncio
    async def test_multiple_regions_rowhouse(self, real_tx_client):
        """RT-12: 여러 지역 연립다세대 조회."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        regions = [("11110", "종로구"), ("11140", "중구"), ("11440", "마포구")]

        print("\n[여러 지역 연립다세대 조회]")
        for sigungu_code, name in regions:
            result = await real_tx_client.fetch_first_item(
                api_url=API_ENDPOINTS["rowhouse"],
                sigungu_code=sigungu_code,
                deal_ymd="202602",
            )
            if result:
                print(
                    f"  {name}: {result.price:,}원 ({result.raw_data.get('mhouse_nm')})"
                )
                assert result.price > 0
            else:
                print(f"  {name}: 데이터 없음")

    @pytest.mark.asyncio
    async def test_multiple_regions_detached(self, real_tx_client):
        """RT-13: 여러 지역 단독/다가구 조회."""
        if not API_KEY:
            pytest.skip("APART_MARKET_PRICE_API_KEY 미설정")

        regions = [("11110", "종로구"), ("11140", "중구"), ("11440", "마포구")]

        print("\n[여러 지역 단독/다가구 조회]")
        for sigungu_code, name in regions:
            result = await real_tx_client.fetch_first_item(
                api_url=API_ENDPOINTS["detached"],
                sigungu_code=sigungu_code,
                deal_ymd="202602",
            )
            if result:
                print(
                    f"  {name}: {result.price:,}원 (연면적 {result.raw_data.get('exclusive_area')}㎡)"
                )
                assert result.price > 0
            else:
                print(f"  {name}: 데이터 없음")


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio

    async def main():
        print("=" * 60)
        print("RealTransactionClient 통합 테스트")
        print("=" * 60)

        if not API_KEY:
            print("\n[ERROR] APART_MARKET_PRICE_API_KEY가 설정되지 않았습니다.")
            return

        print(f"\nAPI Key: {API_KEY[:20]}...{API_KEY[-10:]}")

        async with httpx.AsyncClient() as http:
            client = RealTransactionClientForTest(http, api_key=API_KEY)

            # 1. Health check
            print("\n[1] Health Check")
            healthy = await client.health_check()
            print(f"  결과: {'OK' if healthy else 'FAIL'}")
            if not healthy:
                return

            # 2. 아파트 API 조회
            print("\n[2] 아파트 API 조회 (강남구)")
            result = await client.fetch_first_item(
                api_url=API_ENDPOINTS["apartment"],
                sigungu_code="11680",
                deal_ymd="202602",
            )
            if result:
                print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
                print(f"  아파트: {result.raw_data.get('apt_name')}")
                print(f"  지번: {result.raw_data.get('jibun')}")
                print(f"  전용면적: {result.raw_data.get('exclusive_area')}㎡")

            # 3. 오피스텔 API 조회
            print("\n[3] 오피스텔 API 조회 (강남구)")
            result = await client.fetch_first_item(
                api_url=API_ENDPOINTS["officetel"],
                sigungu_code="11680",
                deal_ymd="202602",
            )
            if result:
                print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
                print(f"  지번: {result.raw_data.get('jibun')}")
                print(f"  건물면적: {result.raw_data.get('exclusive_area')}㎡")
                print(f"  건물유형: {result.raw_data.get('building_type')}")
                print(f"  건물주용도: {result.raw_data.get('building_use')}")

            # 4. 여러 지역 조회
            regions = [("11680", "강남구"), ("11650", "서초구"), ("11440", "마포구")]

            print("\n[4] 여러 지역 아파트 조회")
            for sigungu_code, name in regions:
                result = await client.fetch_first_item(
                    api_url=API_ENDPOINTS["apartment"],
                    sigungu_code=sigungu_code,
                    deal_ymd="202602",
                )
                if result:
                    print(
                        f"  {name}: {result.price:,}원 ({result.raw_data.get('apt_name')})"
                    )

            print("\n[5] 여러 지역 오피스텔 조회")
            for sigungu_code, name in regions:
                result = await client.fetch_first_item(
                    api_url=API_ENDPOINTS["officetel"],
                    sigungu_code=sigungu_code,
                    deal_ymd="202602",
                )
                if result:
                    print(
                        f"  {name}: {result.price:,}원 (건물면적 {result.raw_data.get('exclusive_area')}㎡)"
                    )

            # 6. 연립다세대 API 조회
            print("\n[6] 연립다세대 API 조회 (종로구)")
            result = await client.fetch_first_item(
                api_url=API_ENDPOINTS["rowhouse"],
                sigungu_code="11110",
                deal_ymd="202602",
            )
            if result:
                print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
                print(f"  단지명: {result.raw_data.get('mhouse_nm')}")
                print(f"  지번: {result.raw_data.get('jibun')}")
                print(f"  전용면적: {result.raw_data.get('exclusive_area')}㎡")
                print(f"  주택유형: {result.raw_data.get('house_type')}")
            else:
                print("  데이터 없음")

            # 7. 단독/다가구 API 조회
            print("\n[7] 단독/다가구 API 조회 (종로구)")
            result = await client.fetch_first_item(
                api_url=API_ENDPOINTS["detached"],
                sigungu_code="11110",
                deal_ymd="202602",
            )
            if result:
                print(f"  가격: {result.price:,}원 ({result.price // 100_000_000}억)")
                print(f"  지번: {result.raw_data.get('jibun')}")
                print(f"  연면적: {result.raw_data.get('exclusive_area')}㎡")
                print(f"  대지면적: {result.raw_data.get('plottage_ar')}㎡")
                print(f"  주택유형: {result.raw_data.get('house_type')}")
            else:
                print("  데이터 없음")

            # 8. 여러 지역 연립다세대 조회
            regions_rh = [("11110", "종로구"), ("11140", "중구"), ("11440", "마포구")]

            print("\n[8] 여러 지역 연립다세대 조회")
            for sigungu_code, name in regions_rh:
                result = await client.fetch_first_item(
                    api_url=API_ENDPOINTS["rowhouse"],
                    sigungu_code=sigungu_code,
                    deal_ymd="202602",
                )
                if result:
                    print(
                        f"  {name}: {result.price:,}원 ({result.raw_data.get('mhouse_nm')})"
                    )
                else:
                    print(f"  {name}: 데이터 없음")

            print("\n[9] 여러 지역 단독/다가구 조회")
            for sigungu_code, name in regions_rh:
                result = await client.fetch_first_item(
                    api_url=API_ENDPOINTS["detached"],
                    sigungu_code=sigungu_code,
                    deal_ymd="202602",
                )
                if result:
                    print(
                        f"  {name}: {result.price:,}원 (연면적 {result.raw_data.get('exclusive_area')}㎡)"
                    )
                else:
                    print(f"  {name}: 데이터 없음")

        print("\n" + "=" * 60)
        print("테스트 완료")
        print("=" * 60)

    asyncio.run(main())
