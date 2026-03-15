"""RealTransactionClient 독립 테스트.

국토교통부 실거래가 공개 API 요청·파싱 로직을 Mock 기반으로 검증한다.

테스트 실행법:
    uv run pytest tests/clients/test_real_transaction_client.py -v
"""

from __future__ import annotations

import httpx
import pytest

from tests.clients.conftest import (
    EnrichedPriceQuery,
    HousingType,
    PriceSource,
    ResolvedAddress,
    load_json_fixture,
    make_mock_client,
)
from app.domains.checklist.utils.price.clients.real_transaction_client import (
    RealTransactionClient,
    _API_ENDPOINTS,
    _HOUSING_TYPE_ENDPOINT,
)


# ────────────────────────────────────────────
# Mock handler
# ────────────────────────────────────────────


def _real_tx_handler(json_data: dict | list):
    """국토교통부 실거래가 API 응답을 시뮬레이션하는 핸들러."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=json_data)

    return handler


def _empty_handler():
    """빈 응답 핸들러."""
    return _real_tx_handler(load_json_fixture("real_transaction", "empty_response"))


def _http_error_handler():
    """HTTP 에러 핸들러."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    return handler


# ────────────────────────────────────────────
# Tests: 클라이언트 속성
# ────────────────────────────────────────────


class TestRealTransactionClientProperties:
    """RealTransactionClient 속성 검증."""

    def test_source_name(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RealTransactionClient(
            httpx.AsyncClient(transport=transport), api_key="test-key"
        )
        assert client.source_name == "real_transaction"
        assert client.source == PriceSource.REAL_TRANSACTION
        assert client.is_crawling is False

    def test_base_url(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RealTransactionClient(
            httpx.AsyncClient(transport=transport), api_key="test-key"
        )
        assert "apis.data.go.kr" in client.base_url


class TestApiEndpoints:
    """API 엔드포인트 매핑 검증."""

    def test_all_housing_types_mapped(self):
        """모든 HousingType이 엔드포인트에 매핑되어 있는지 확인."""
        for housing_type in HousingType:
            assert housing_type in _HOUSING_TYPE_ENDPOINT

    def test_endpoint_urls(self):
        """엔드포인트 URL 형식 확인."""
        for key, url in _API_ENDPOINTS.items():
            assert "apis.data.go.kr" in url
            assert "RTMSDataSvc" in url


# ────────────────────────────────────────────
# Tests: 주소 키 추출
# ────────────────────────────────────────────


class TestExtractAddressKey:
    """_extract_address_key 검증."""

    def test_extract_keys(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RealTransactionClient(httpx.AsyncClient(transport=transport))

        address = ResolvedAddress(
            sigungu_code="11680",
            bonbun="718",
            bubun="2",
        )

        result = client._extract_address_key(address)

        assert result["sigungu_code"] == "11680"
        assert result["bonbun"] == "718"
        assert result["bubun"] == "2"

    def test_extract_keys_zero_bubun(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RealTransactionClient(httpx.AsyncClient(transport=transport))

        address = ResolvedAddress(
            sigungu_code="11680",
            bonbun="718",
            bubun="0",
        )

        result = client._extract_address_key(address)

        assert result["bubun"] == "0"


# ────────────────────────────────────────────
# Tests: 거래 내역 필터링
# ────────────────────────────────────────────


class TestFilterItems:
    """_filter_items 검증."""

    @pytest.fixture
    def client(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        return RealTransactionClient(httpx.AsyncClient(transport=transport))

    @pytest.fixture
    def items(self):
        """테스트용 거래 내역."""
        return [
            {
                "지번": "718",
                "부번": "2",
                "전용면적": "84.82",
                "거래금액": "135,000",
                "년": "2026",
                "월": "1",
                "일": "15",
            },
            {
                "지번": "718",
                "부번": "3",
                "전용면적": "84.82",
                "거래금액": "130,000",
                "년": "2025",
                "월": "12",
                "일": "20",
            },
            {
                "지번": "720",
                "부번": "1",
                "전용면적": "59.50",
                "거래금액": "95,000",
                "년": "2026",
                "월": "1",
                "일": "10",
            },
        ]

    def test_filter_by_bonbun_bubun(self, client, items):
        """본번/부번 매칭."""
        result = client._filter_items(items, "718", "2", 84.0, None)
        assert len(result) == 1
        assert result[0]["거래금액"] == "135,000"

    def test_filter_bonbun_only(self, client, items):
        """본번만 매칭 (부번 0)."""
        result = client._filter_items(items, "718", "0", 84.0, None)
        # bubun이 "0"이면 부번 검사 스킵
        assert len(result) == 2

    def test_filter_by_area_tolerance(self, client, items):
        """전용면적 ±3㎡ 허용."""
        result = client._filter_items(items, "718", "2", 82.0, None)
        # 84.82 - 82.0 = 2.82 < 3 → 매칭됨
        assert len(result) == 1

    def test_filter_area_exceeds_tolerance(self, client, items):
        """전용면적 3㎡ 초과."""
        result = client._filter_items(items, "718", "2", 80.0, None)
        # 84.82 - 80.0 = 4.82 > 3 → 매칭 안됨
        assert len(result) == 0

    def test_filter_no_match(self, client, items):
        """매칭 없음."""
        result = client._filter_items(items, "999", "1", 84.0, None)
        assert len(result) == 0

    def test_filter_dash_format_bonbun(self, client):
        """본번이 '123-45' 형식인 경우 분리."""
        items = [{"지번": "718-2", "전용면적": "84.82", "거래금액": "135,000"}]
        result = client._filter_items(items, "718", "2", 84.0, None)
        assert len(result) == 1


# ────────────────────────────────────────────
# Tests: 거래일 추출
# ────────────────────────────────────────────


class TestExtractDealDate:
    """_extract_deal_date 검증."""

    def test_korean_keys(self):
        """한글 키 (년/월/일)."""
        item = {"년": "2026", "월": "1", "일": "15"}
        result = RealTransactionClient._extract_deal_date(item)
        assert result == "20260115"

    def test_english_keys(self):
        """영문 키 (dealYear/dealMonth/dealDay)."""
        item = {"dealYear": "2026", "dealMonth": "2", "dealDay": "5"}
        result = RealTransactionClient._extract_deal_date(item)
        assert result == "20260205"

    def test_month_zero_padding(self):
        """월/일 2자리 패딩."""
        item = {"년": "2026", "월": "3", "일": "7"}
        result = RealTransactionClient._extract_deal_date(item)
        assert result == "20260307"

    def test_missing_keys(self):
        """키 없음."""
        item = {}
        result = RealTransactionClient._extract_deal_date(item)
        assert result == "00000000"


# ────────────────────────────────────────────
# Tests: 거래금액 추출
# ────────────────────────────────────────────


class TestExtractPrice:
    """_extract_price 검증."""

    def test_korean_key_with_comma(self):
        """한글 키 + 쉼표 포함."""
        item = {"거래금액": "135,000"}
        result = RealTransactionClient._extract_price(item)
        # 135,000만원 = 13.5억원
        assert result == 1_350_000_000

    def test_english_key(self):
        """영문 키."""
        item = {"dealAmount": "65000"}
        result = RealTransactionClient._extract_price(item)
        # 65,000만원 = 6.5억원
        assert result == 650_000_000

    def test_none_value(self):
        """값 없음."""
        item = {}
        result = RealTransactionClient._extract_price(item)
        assert result is None

    def test_invalid_value(self):
        """잘못된 값."""
        item = {"거래금액": "미정"}
        result = RealTransactionClient._extract_price(item)
        assert result is None

    def test_empty_string(self):
        """빈 문자열."""
        item = {"거래금액": ""}
        result = RealTransactionClient._extract_price(item)
        assert result is None


# ────────────────────────────────────────────
# Tests: 월별 조회
# ────────────────────────────────────────────


class TestFetchMonth:
    """_fetch_month 검증."""

    @pytest.mark.asyncio
    async def test_fetch_success_multiple_items(self):
        """다중 항목 정상 조회."""
        data = load_json_fixture("real_transaction", "apartment_trade")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._fetch_month(
            api_url=_API_ENDPOINTS["apartment"],
            sigungu_code="11680",
            deal_ymd="202601",
            bonbun="718",
            bubun="2",
            exclusive_area=84.0,
            building_name="멀티캠퍼스아파트",
        )

        assert result is not None
        assert result.source == "real_transaction"
        assert result.price_type == "실거래가"
        # 가장 최근 거래: 2026년 1월 15일, 135,000만원
        assert result.price == 1_350_000_000

    @pytest.mark.asyncio
    async def test_fetch_success_single_item(self):
        """단일 항목 (dict) 정상 조회."""
        data = load_json_fixture("real_transaction", "single_item")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._fetch_month(
            api_url=_API_ENDPOINTS["apartment"],
            sigungu_code="11680",
            deal_ymd="202602",
            bonbun="718",
            bubun="2",
            exclusive_area=84.0,
            building_name="멀티캠퍼스아파트",
        )

        assert result is not None
        # 140,000만원 = 14억원
        assert result.price == 1_400_000_000

    @pytest.mark.asyncio
    async def test_fetch_empty(self):
        """빈 응답."""
        http = make_mock_client(_empty_handler())
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._fetch_month(
            api_url=_API_ENDPOINTS["apartment"],
            sigungu_code="11680",
            deal_ymd="202601",
            bonbun="999",
            bubun="0",
            exclusive_area=84.0,
            building_name=None,
        )

        assert result is None

    @pytest.mark.asyncio
    async def test_fetch_no_match(self):
        """매칭 없음."""
        data = load_json_fixture("real_transaction", "apartment_trade")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._fetch_month(
            api_url=_API_ENDPOINTS["apartment"],
            sigungu_code="11680",
            deal_ymd="202601",
            bonbun="999",  # 존재하지 않는 본번
            bubun="0",
            exclusive_area=84.0,
            building_name=None,
        )

        assert result is None

    @pytest.mark.asyncio
    async def test_fetch_officetel(self):
        """오피스텔 조회."""
        data = load_json_fixture("real_transaction", "officetel_trade")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._fetch_month(
            api_url=_API_ENDPOINTS["officetel"],
            sigungu_code="11680",
            deal_ymd="202601",
            bonbun="718",
            bubun="2",
            exclusive_area=33.0,
            building_name=None,
        )

        assert result is not None
        # 45,000만원 = 4.5억원
        assert result.price == 450_000_000


# ────────────────────────────────────────────
# Tests: 전체 흐름
# ────────────────────────────────────────────


class TestDoFetch:
    """_do_fetch 전체 흐름 검증."""

    @pytest.fixture
    def base_address(self) -> ResolvedAddress:
        return ResolvedAddress(
            road_address="서울특별시 강남구 테헤란로 212",
            sigungu_code="11680",
            bonbun="718",
            bubun="2",
            building_name="멀티캠퍼스아파트",
        )

    @pytest.fixture
    def base_query(self, base_address) -> EnrichedPriceQuery:
        return EnrichedPriceQuery(
            address=base_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

    @pytest.mark.asyncio
    async def test_do_fetch_success(self, base_query):
        """정상 조회."""
        data = load_json_fixture("real_transaction", "apartment_trade")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._do_fetch(base_query)

        assert result is not None
        assert result.source == "real_transaction"
        assert result.price == 1_350_000_000

    @pytest.mark.asyncio
    async def test_do_fetch_no_transactions(self, base_query):
        """12개월 내 거래 없음."""
        http = make_mock_client(_empty_handler())
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._do_fetch(base_query)

        assert result is None

    @pytest.mark.asyncio
    async def test_do_fetch_rowhouse(self, base_address):
        """연립/다세대 조회."""
        data = load_json_fixture("real_transaction", "rowhouse_trade")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        # fixture: jibun="178-84", excluUseAr=57.21
        address = ResolvedAddress(
            sigungu_code="11110",
            bonbun="178",
            bubun="84",
            building_name="현진빌라B동",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.ROWHOUSE,
            exclusive_area=57.0,  # 57.21과 ±3㎡ 내
        )

        result = await client._do_fetch(query)

        assert result is not None
        # 36,900만원 = 3.69억원
        assert result.price == 369_000_000

    @pytest.mark.asyncio
    async def test_do_fetch_detached(self):
        """단독주택 조회."""
        data = load_json_fixture("real_transaction", "detached_trade")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        # fixture: jibun="456-7", totalFloorAr=120.2
        address = ResolvedAddress(
            sigungu_code="11110",
            bonbun="456",
            bubun="7",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.DETACHED,
            exclusive_area=120.0,  # 120.2와 ±3㎡ 내
        )

        result = await client._do_fetch(query)

        assert result is not None
        # 98,700만원 = 9.87억원
        assert result.price == 987_000_000


# ────────────────────────────────────────────
# Tests: Health Check
# ────────────────────────────────────────────


class TestHealthCheck:
    """health_check 검증."""

    @pytest.mark.asyncio
    async def test_health_check_success(self):
        """정상 응답."""
        http = make_mock_client(lambda r: httpx.Response(200))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client.health_check()

        assert result is True

    @pytest.mark.asyncio
    async def test_health_check_http_error(self):
        """HTTP 에러."""
        http = make_mock_client(_http_error_handler())
        client = RealTransactionClient(http, api_key="test-key")

        result = await client.health_check()

        assert result is False

    @pytest.mark.asyncio
    async def test_health_check_non_200(self):
        """비정상 상태 코드."""
        http = make_mock_client(lambda r: httpx.Response(500))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client.health_check()

        assert result is False


# ────────────────────────────────────────────
# Tests: 최근 거래 선택
# ────────────────────────────────────────────


class TestLatestTransaction:
    """가장 최근 거래 선택 검증."""

    @pytest.mark.asyncio
    async def test_selects_latest_transaction(self):
        """여러 거래 중 가장 최근 거래 선택."""
        data = load_json_fixture("real_transaction", "apartment_trade")
        http = make_mock_client(_real_tx_handler(data))
        client = RealTransactionClient(http, api_key="test-key")

        result = await client._fetch_month(
            api_url=_API_ENDPOINTS["apartment"],
            sigungu_code="11680",
            deal_ymd="202601",
            bonbun="718",
            bubun="2",
            exclusive_area=84.0,
            building_name=None,
        )

        assert result is not None
        # 2026년 1월 15일 거래 (135,000만원)이 2025년 12월 20일 (130,000만원)보다 최신
        assert result.price == 1_350_000_000
        assert result.raw_data["deal_amount"] == "135,000"
