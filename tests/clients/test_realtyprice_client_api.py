"""RealtyPriceClient 독립 테스트.

공시가격 알리미(realtyprice.kr) JSON API 조회·파싱 로직을 Mock 기반으로 검증한다.

실행법
    uv run pytest tests/clients/test_realtyprice_client_api.py -v
"""

from __future__ import annotations

import json

import httpx
import pytest

from tests.clients.conftest import (
    PriceSource,
    load_fixture,
    load_json_fixture,
    make_mock_client,
)
from app.domains.price.clients.realtyprice_client_api import (
    RealtyPriceClient,
)


# ────────────────────────────────────────────
# Mock handler
# ────────────────────────────────────────────


def _realtyprice_handler(fixture_map: dict[str, str]):
    """URL 패턴별 JSON fixture를 반환하는 핸들러."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for pattern, json_text in fixture_map.items():
            if pattern in url:
                return httpx.Response(
                    200,
                    text=json_text,
                    headers={"content-type": "application/json"},
                )
        return httpx.Response(404)

    return handler


def _empty_json_response() -> str:
    """빈 결과 JSON 응답."""
    return json.dumps(
        {"view": None, "model": {"list": None, "totalCnt": 0}, "viewName": "jsonView"}
    )


def _search_apt_response(apt_code: str = "12345", notice_date: str = "2025.1.1") -> str:
    """searchApt.search 응답 (apt_code, dong_code, ho_code 검색용)."""
    return json.dumps(
        {
            "view": None,
            "model": {
                "list": [
                    {"code": apt_code, "notice_date": notice_date, "name": "테스트동"}
                ],
                "totalCnt": 1,
            },
            "viewName": "jsonView",
        }
    )


# ────────────────────────────────────────────
# Tests
# ────────────────────────────────────────────


class TestRealtyPriceClientProperties:
    def test_source_name(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RealtyPriceClient(httpx.AsyncClient(transport=transport))
        assert client.source_name == "realtyprice"
        assert client.source == PriceSource.REALTYPRICE
        assert client.is_crawling is False


class TestParsePnu:
    """PNU 코드 파싱 검증."""

    def test_parse_standard_pnu(self):
        """19자리 PNU → reg/eub/san/bun1/bun2."""
        result = RealtyPriceClient._parse_pnu("1168010100101230045")
        assert result == {
            "reg": "11680",
            "eub": "10100",
            "san": "1",
            "bun1": "0123",
            "bun2": "0045",
        }

    def test_parse_pnu_non_san(self):
        """산이 아닌 토지 (san=0)."""
        result = RealtyPriceClient._parse_pnu("1120010200007180002")
        assert result["san"] == "0"
        assert result["bun1"] == "0718"
        assert result["bun2"] == "0002"


class TestParsePriceValue:
    """_parse_price_value 정적 메서드 검증."""

    def test_billion_won(self):
        """억 단위 "1,126,000,000" → 1126000000."""
        assert RealtyPriceClient._parse_price_value("1,126,000,000") == 1_126_000_000

    def test_hundred_million_won(self):
        """억 미만 "423,000,000" → 423000000."""
        assert RealtyPriceClient._parse_price_value("423,000,000") == 423_000_000

    def test_million_won(self):
        """백만 "1,500,000" → 1500000 (원/㎡)."""
        assert RealtyPriceClient._parse_price_value("1,500,000") == 1_500_000

    def test_empty_text(self):
        assert RealtyPriceClient._parse_price_value("") is None

    def test_non_numeric(self):
        assert RealtyPriceClient._parse_price_value("해당없음") is None

    def test_whitespace(self):
        assert RealtyPriceClient._parse_price_value("  950,000,000  ") == 950_000_000


class TestExtractList:
    """_extract_list 응답 추출 검증."""

    def test_normal_response(self):
        data = {"model": {"list": [{"a": 1}], "totalCnt": 1}}
        assert RealtyPriceClient._extract_list(data) == [{"a": 1}]

    def test_null_list(self):
        data = {"model": {"list": None, "totalCnt": 0}}
        assert RealtyPriceClient._extract_list(data) == []

    def test_missing_model(self):
        data = {"viewName": "jsonView"}
        assert RealtyPriceClient._extract_list(data) == []

    def test_empty_model(self):
        data = {"model": {}}
        assert RealtyPriceClient._extract_list(data) == []


class TestMatchApartmentPrice:
    """공동주택 면적 매칭 검증."""

    def setup_method(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        self.client = RealtyPriceClient(httpx.AsyncClient(transport=transport))
        self.items = load_json_fixture("realtyprice", "apartment_price.json")["model"][
            "list"
        ]

    def test_area_match_84(self):
        """84㎡ → 84.82㎡ 매칭 → 950,000,000원."""
        result = self.client._match_apartment_price(self.items, 84.0, 2025)
        assert result == 950_000_000

    def test_area_match_60(self):
        """60㎡ → 59.95㎡ 매칭 → 650,000,000원."""
        result = self.client._match_apartment_price(self.items, 60.0, 2025)
        assert result == 650_000_000

    def test_area_match_114(self):
        """114㎡ → 114.50㎡ 매칭 → 1,300,000,000원."""
        result = self.client._match_apartment_price(self.items, 114.0, 2025)
        assert result == 1_300_000_000

    def test_previous_year_fallback(self):
        """2024년도 데이터 매칭."""
        result = self.client._match_apartment_price(self.items, 84.0, 2024)
        assert result == 900_000_000

    def test_no_match_wrong_year(self):
        """없는 연도 → None."""
        result = self.client._match_apartment_price(self.items, 84.0, 2020)
        assert result is None

    def test_empty_items(self):
        result = self.client._match_apartment_price([], 84.0, 2025)
        assert result is None


class TestDoFetchRouting:
    """housing_type에 따른 분기 검증."""

    @pytest.mark.asyncio
    async def test_do_fetch_apartment(self, sample_query):
        """아파트 → _fetch_apartment_price 호출."""
        json_text = load_fixture("realtyprice", "apartment_price.json")
        http = make_mock_client(
            _realtyprice_handler(
                {
                    "searchApt.search": _search_apt_response(),  # apt_code/dong_code/ho_code 검색
                    "townPriceListPastYearMap": json_text,  # 가격 조회
                }
            )
        )
        client = RealtyPriceClient(http)

        result = await client._do_fetch(sample_query)

        assert result is not None
        assert result.price_type == "공동주택공시가격"
        assert result.price == 950_000_000

    @pytest.mark.asyncio
    async def test_do_fetch_detached(self, detached_query):
        """단독주택 → _fetch_individual_house_price 호출."""
        json_text = load_fixture("realtyprice", "individual_house_price.json")
        http = make_mock_client(_realtyprice_handler({"hpiSearchListApi": json_text}))
        client = RealtyPriceClient(http)

        result = await client._do_fetch(detached_query)

        assert result is not None
        assert result.price_type == "개별단독주택공시가격"
        assert result.price == 850_000_000

    @pytest.mark.asyncio
    async def test_do_fetch_apartment_empty(self, sample_query):
        """공동주택 결과 없음 → None."""
        http = make_mock_client(
            _realtyprice_handler(
                {
                    "searchApt.search": _search_apt_response(),  # apt_code 검색은 성공
                    "townPriceListPastYearMap": _empty_json_response(),  # 가격 조회는 빈 결과
                }
            )
        )
        client = RealtyPriceClient(http)

        result = await client._do_fetch(sample_query)

        assert result is None

    @pytest.mark.asyncio
    async def test_do_fetch_detached_empty(self, detached_query):
        """단독주택 결과 없음 → None (전년도 fallback까지 실패)."""
        http = make_mock_client(
            _realtyprice_handler({"hpiSearchListApi": _empty_json_response()})
        )
        client = RealtyPriceClient(http)

        result = await client._do_fetch(detached_query)

        assert result is None


class TestFetchLandPrice:
    """개별공시지가 별도 호출 검증."""

    @pytest.mark.asyncio
    async def test_fetch_land_price_success(self, sample_query):
        json_text = load_fixture("realtyprice", "land_price.json")
        http = make_mock_client(_realtyprice_handler({"gsiSearchListApi": json_text}))
        client = RealtyPriceClient(http)

        result = await client.fetch_land_price(sample_query)

        assert result is not None
        assert result.price_type == "개별공시지가"
        assert result.price == 15_200_000
        assert result.raw_data["unit"] == "원/㎡"

    @pytest.mark.asyncio
    async def test_fetch_land_price_empty(self, sample_query):
        """결과 없음 → None (전년도 fallback까지)."""
        http = make_mock_client(
            _realtyprice_handler({"gsiSearchListApi": _empty_json_response()})
        )
        client = RealtyPriceClient(http)

        result = await client.fetch_land_price(sample_query)

        assert result is None

    @pytest.mark.asyncio
    async def test_fetch_land_price_error_returns_none(self, sample_query):
        """에러 발생 시 None 반환."""

        def error_handler(r):
            raise httpx.ConnectError("refused")

        http = make_mock_client(error_handler)
        client = RealtyPriceClient(http)

        result = await client.fetch_land_price(sample_query)

        assert result is None


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_check_success(self):
        json_text = json.dumps(
            {"model": {"list": [], "totalCnt": 0}, "viewName": "jsonView"}
        )
        http = make_mock_client(_realtyprice_handler({"gssSearchList": json_text}))
        client = RealtyPriceClient(http)
        assert await client.health_check() is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self):
        def error_handler(r):
            raise httpx.ConnectError("refused")

        http = make_mock_client(error_handler)
        client = RealtyPriceClient(http)
        assert await client.health_check() is False
