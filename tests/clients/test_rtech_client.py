"""RtechClient 독립 테스트.

부동산테크(R-Tech) 시세 API 요청·파싱 로직을 Mock 기반으로 검증한다.
"""

from __future__ import annotations

import httpx
import pytest

from tests.clients.conftest import load_json_fixture, make_mock_client, PriceSource
from app.domains.checklist.utils.price.clients.rtech_client import RtechClient


# ────────────────────────────────────────────
# Mock handler
# ────────────────────────────────────────────


def _rtech_handler(search_data: dict, price_data: dict):
    """R-Tech API 응답 시뮬레이션 핸들러."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/property/search" in url:
            return httpx.Response(200, json=search_data)
        elif "/property/" in url and "/price" in url:
            return httpx.Response(200, json=price_data)
        return httpx.Response(404)

    return handler


# ────────────────────────────────────────────
# Tests
# ────────────────────────────────────────────


class TestRtechClientProperties:
    def test_source_name(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RtechClient(httpx.AsyncClient(transport=transport))
        assert client.source_name == "rtech"
        assert client.source == PriceSource.RTECH
        assert client.is_crawling is False


class TestSearchProperty:
    @pytest.mark.asyncio
    async def test_search_property_by_road_address(self):
        """도로명 주소로 매물 검색 성공."""
        search_data = load_json_fixture("rtech", "search_property_success")
        http = make_mock_client(_rtech_handler(search_data, {}))
        client = RtechClient(http)

        result = await client._search_property(
            {"road_address": "서울 강남구 테헤란로 212", "jibun_address": ""},
            exclusive_area=84.0,
        )

        assert result is not None
        assert result["id"] == "PROP002"  # 84.95가 84에 가장 가까움

    @pytest.mark.asyncio
    async def test_search_property_fallback_jibun(self):
        """도로명 빈 값 → 지번 주소로 재시도."""
        search_data = load_json_fixture("rtech", "search_property_success")

        call_count = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            call_count["n"] += 1
            if "/property/search" in str(request.url):
                return httpx.Response(200, json=search_data)
            return httpx.Response(404)

        http = make_mock_client(handler)
        client = RtechClient(http)

        result = await client._search_property(
            {"road_address": "", "jibun_address": "서울 강남구 역삼동 718-2"},
            exclusive_area=84.0,
        )

        assert result is not None

    @pytest.mark.asyncio
    async def test_search_property_empty(self):
        """검색 결과 없음 → None."""
        empty = {"result": {"items": []}}
        http = make_mock_client(_rtech_handler(empty, {}))
        client = RtechClient(http)

        result = await client._search_property(
            {"road_address": "존재하지않는주소", "jibun_address": ""},
            exclusive_area=84.0,
        )

        assert result is None


class TestGetMarketPrice:
    @pytest.mark.asyncio
    async def test_get_market_price_success(self):
        """시세 조회 → 만원→원 변환."""
        price_data = load_json_fixture("rtech", "get_market_price_success")
        http = make_mock_client(_rtech_handler({}, price_data))
        client = RtechClient(http)

        result = await client._get_market_price({"id": "PROP002"})

        assert result is not None
        # "130,000" → 130000 × 10000 = 1,300,000,000
        assert result["price"] == 1_300_000_000

    @pytest.mark.asyncio
    async def test_get_market_price_absent(self):
        """시세 필드 없음 → None."""
        no_price = {"result": {}}
        http = make_mock_client(_rtech_handler({}, no_price))
        client = RtechClient(http)

        result = await client._get_market_price({"id": "PROP002"})

        assert result is None


class TestFindBestMatch:
    def test_closest_area_selected(self):
        items = [
            {"exclusiveArea": "60.0"},
            {"exclusiveArea": "84.5"},
            {"exclusiveArea": "115.0"},
        ]
        result = RtechClient._find_best_match(items, 84.0)
        assert result is not None
        assert result["exclusiveArea"] == "84.5"

    def test_empty_items(self):
        assert RtechClient._find_best_match([], 84.0) is None


class TestDoFetch:
    @pytest.mark.asyncio
    async def test_do_fetch_full_flow(self, sample_query):
        """전체 흐름: 검색 → 시세 → PriceResult."""
        search_data = load_json_fixture("rtech", "search_property_success")
        price_data = load_json_fixture("rtech", "get_market_price_success")
        http = make_mock_client(_rtech_handler(search_data, price_data))
        client = RtechClient(http)

        result = await client._do_fetch(sample_query)

        assert result is not None
        assert result.source == "rtech"
        assert result.price_type == "부동산원시세"
        assert result.price == 1_300_000_000


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_check_success(self):
        http = make_mock_client(lambda r: httpx.Response(200))
        client = RtechClient(http)
        assert await client.health_check() is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self):
        def fail(r):
            raise httpx.ConnectError("refused")

        http = make_mock_client(fail)
        client = RtechClient(http)
        assert await client.health_check() is False
