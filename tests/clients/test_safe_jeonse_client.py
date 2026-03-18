"""SafeJeonseClient 단위 테스트.

안심전세 소규모단지 시세 API 요청·파싱 로직을 Mock 기반으로 검증한다.

테스트 실행법:
    uv run pytest tests/clients/test_safe_jeonse_client.py -v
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
from app.domains.checklist.utils.price.clients.safe_jeonse_client import (
    SafeJeonseClient,
    RTECH_BASE_URL,
)


# ────────────────────────────────────────────
# Mock handler
# ────────────────────────────────────────────


def _safe_jeonse_handler(
    search_data: list | None = None,
    house_list_data: list | None = None,
    price_list_data: list | None = None,
):
    """안심전세 API 응답 시뮬레이션 핸들러.

    Note: search_data에 X, Y 좌표가 포함되어야 _resolve_house_list가 작동함.
    """
    search_data = search_data or []
    house_list_data = house_list_data or []
    price_list_data = price_list_data or []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/land/landMap.do" in url:
            return httpx.Response(200, text="<html>session</html>")
        elif "/land/findKeywordBySmallHouse.do" in url:
            return httpx.Response(200, json=search_data)
        elif "/land/getSmallHouseList.do" in url:
            # bounding box (x1, y1, x2, y2) 또는 addrCode 파라미터 처리
            return httpx.Response(200, json=house_list_data)
        elif "/smallComplex/getMpPriceAreaList.do" in url:
            return httpx.Response(200, json=price_list_data)
        return httpx.Response(404)

    return handler


# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
def villa_address() -> ResolvedAddress:
    """테스트용 빌라 주소 (은평구 불광동)."""
    return ResolvedAddress(
        bjdong_code="1138010800",
        sigungu_code="11380",
        bjdong="불광동",
        building_name="정현빌라",
        lat=37.6023862,
        lng=126.9136897,
    )


@pytest.fixture
def villa_query(villa_address) -> EnrichedPriceQuery:
    """테스트용 빌라 쿼리."""
    return EnrichedPriceQuery(
        address=villa_address,
        housing_type=HousingType.ROWHOUSE,
        exclusive_area=77.79,
    )


# ────────────────────────────────────────────
# Tests: 클라이언트 속성
# ────────────────────────────────────────────


class TestSafeJeonseClientProperties:
    """SafeJeonseClient 속성 검증."""

    def test_source_name(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = SafeJeonseClient(httpx.AsyncClient(transport=transport))
        assert client.source_name == "safe_jeonse"
        assert client.source == PriceSource.SAFE_JEONSE
        assert client.is_crawling is True

    def test_base_url(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = SafeJeonseClient(httpx.AsyncClient(transport=transport))
        assert client.base_url == RTECH_BASE_URL


# ────────────────────────────────────────────
# Tests: 소규모단지 검색
# ────────────────────────────────────────────


class TestSearchSmallHouse:
    """소규모단지 검색 테스트."""

    @pytest.mark.asyncio
    async def test_search_success(self):
        """키워드 검색 성공."""
        search_data = load_json_fixture("safe_jeonse", "search_result_success")
        http = make_mock_client(_safe_jeonse_handler(search_data=search_data))
        client = SafeJeonseClient(http)

        result = await client._search_small_house("정현빌라")

        assert len(result) == 2
        assert result[0]["APT_NAME"] == "정현빌라"
        assert result[0]["APT_SEQ"] == "12296838"

    @pytest.mark.asyncio
    async def test_search_empty_keyword(self):
        """빈 키워드 → 빈 리스트."""
        http = make_mock_client(_safe_jeonse_handler())
        client = SafeJeonseClient(http)

        result = await client._search_small_house("")

        assert result == []


# ────────────────────────────────────────────
# Tests: 소규모단지 목록 조회
# ────────────────────────────────────────────


class TestGetSmallHouseList:
    """소규모단지 목록 조회 테스트."""

    @pytest.mark.asyncio
    async def test_get_list_by_coord_success(self):
        """좌표 기반 목록 조회 성공."""
        house_list = load_json_fixture("safe_jeonse", "house_list_success")
        http = make_mock_client(_safe_jeonse_handler(house_list_data=house_list))
        client = SafeJeonseClient(http)

        # WGS84 좌표 (불광동)
        result = await client._get_small_house_list_by_coord(37.6023862, 126.9136897)

        assert len(result) == 3
        assert result[0]["APT_NAME"] == "정현빌라"

    @pytest.mark.asyncio
    async def test_get_list_by_tm_success(self):
        """TM 좌표 기반 목록 조회 성공."""
        house_list = load_json_fixture("safe_jeonse", "house_list_success")
        http = make_mock_client(_safe_jeonse_handler(house_list_data=house_list))
        client = SafeJeonseClient(http)

        # TM 좌표 (X, Y)
        result = await client._get_small_house_list_by_tm(188398.0, 461364.0)

        assert len(result) == 3
        assert result[0]["APT_NAME"] == "정현빌라"

    @pytest.mark.asyncio
    async def test_get_list_empty(self):
        """목록 없음 → 빈 리스트."""
        http = make_mock_client(_safe_jeonse_handler(house_list_data=[]))
        client = SafeJeonseClient(http)

        result = await client._get_small_house_list_by_coord(37.5, 127.0)

        assert result == []

    @pytest.mark.asyncio
    async def test_get_list_by_addr_code_returns_empty(self):
        """법정동코드만으로 조회 시 빈 리스트 반환 (R-Tech API 제약)."""
        house_list = load_json_fixture("safe_jeonse", "house_list_success")
        http = make_mock_client(_safe_jeonse_handler(house_list_data=house_list))
        client = SafeJeonseClient(http)

        # 좌표 없이 addr_code만 전달하면 빈 리스트 반환
        result = await client._get_small_house_list("1138010800")

        assert result == []


# ────────────────────────────────────────────
# Tests: 건물명 매칭
# ────────────────────────────────────────────


class TestFindHouseByName:
    """건물명 매칭 테스트."""

    @pytest.fixture
    def client(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        return SafeJeonseClient(httpx.AsyncClient(transport=transport))

    def test_exact_match(self, client):
        """정확히 일치하는 건물명."""
        house_list = [
            {"APT_SEQ": "1", "APT_NAME": "행복빌라"},
            {"APT_SEQ": "2", "APT_NAME": "정현빌라"},
        ]

        result = client._find_house_by_name(house_list, "정현빌라")

        assert result is not None
        assert result["APT_SEQ"] == "2"

    def test_partial_match(self, client):
        """부분 일치하는 건물명."""
        house_list = [
            {"APT_SEQ": "1", "APT_NAME": "정현빌라 101동"},
        ]

        result = client._find_house_by_name(house_list, "정현빌라")

        assert result is not None
        assert result["APT_SEQ"] == "1"

    def test_no_match(self, client):
        """일치하는 건물명 없음."""
        house_list = [
            {"APT_SEQ": "1", "APT_NAME": "행복빌라"},
        ]

        result = client._find_house_by_name(house_list, "정현빌라")

        assert result is None

    def test_empty_building_name(self, client):
        """건물명 없으면 첫 번째 반환."""
        house_list = [
            {"APT_SEQ": "1", "APT_NAME": "행복빌라"},
            {"APT_SEQ": "2", "APT_NAME": "정현빌라"},
        ]

        result = client._find_house_by_name(house_list, "")

        assert result is not None
        assert result["APT_SEQ"] == "1"

    def test_space_normalized_match(self, client):
        """공백 제거 후 매칭."""
        house_list = [
            {"APT_SEQ": "1", "APT_NAME": "정 현 빌라"},
        ]

        result = client._find_house_by_name(house_list, "정현빌라")

        assert result is not None
        assert result["APT_SEQ"] == "1"


# ────────────────────────────────────────────
# Tests: 전용면적 매칭
# ────────────────────────────────────────────


class TestFindClosestArea:
    """전용면적 매칭 테스트."""

    def test_closest_area_selected(self):
        """가장 근접한 면적 선택."""
        price_list = [
            {"PRIV_AREA": "59.94", "avgPrice": 25200},
            {"PRIV_AREA": "73.59", "avgPrice": 31650},
            {"PRIV_AREA": "77.79", "avgPrice": 33800},
        ]

        result = SafeJeonseClient._find_closest_area(price_list, 75.0)

        assert result is not None
        assert result["PRIV_AREA"] == "73.59"

    def test_exact_area_match(self):
        """정확히 일치하는 면적."""
        price_list = [
            {"PRIV_AREA": "59.94", "avgPrice": 25200},
            {"PRIV_AREA": "77.79", "avgPrice": 33800},
        ]

        result = SafeJeonseClient._find_closest_area(price_list, 77.79)

        assert result is not None
        assert result["PRIV_AREA"] == "77.79"

    def test_empty_list(self):
        """빈 리스트 → None."""
        assert SafeJeonseClient._find_closest_area([], 80.0) is None

    def test_missing_area_field(self):
        """면적 필드 없는 항목 무시."""
        price_list = [
            {"avgPrice": 25200},  # PRIV_AREA 없음
            {"PRIV_AREA": "77.79", "avgPrice": 33800},
        ]

        result = SafeJeonseClient._find_closest_area(price_list, 80.0)

        assert result is not None
        assert result["PRIV_AREA"] == "77.79"


# ────────────────────────────────────────────
# Tests: 시세 조회
# ────────────────────────────────────────────


class TestGetPrice:
    """시세 조회 테스트."""

    @pytest.mark.asyncio
    async def test_get_price_success(self):
        """시세 조회 성공."""
        price_list = load_json_fixture("safe_jeonse", "price_area_list_success")
        http = make_mock_client(_safe_jeonse_handler(price_list_data=price_list))
        client = SafeJeonseClient(http)

        result = await client._get_price("12296838", 77.79)

        assert result is not None
        # lowerPrice=31200 만원 → 312,000,000원 (하한가 기준)
        assert result["price"] == 312_000_000
        assert result["raw"]["priv_area"] == "77.79"

    @pytest.mark.asyncio
    async def test_get_price_closest_area(self):
        """근접 면적 시세 조회."""
        price_list = load_json_fixture("safe_jeonse", "price_area_list_success")
        http = make_mock_client(_safe_jeonse_handler(price_list_data=price_list))
        client = SafeJeonseClient(http)

        # 80.0 → 77.79가 가장 가까움
        result = await client._get_price("12296838", 80.0)

        assert result is not None
        assert result["raw"]["priv_area"] == "77.79"

    @pytest.mark.asyncio
    async def test_get_price_empty(self):
        """시세 데이터 없음 → None."""
        http = make_mock_client(_safe_jeonse_handler(price_list_data=[]))
        client = SafeJeonseClient(http)

        result = await client._get_price("12296838", 80.0)

        assert result is None


# ────────────────────────────────────────────
# Tests: 전체 흐름
# ────────────────────────────────────────────


class TestDoFetch:
    """전체 fetch 흐름 테스트."""

    @pytest.mark.asyncio
    async def test_do_fetch_full_flow(self, villa_query):
        """전체 흐름: 검색 → 매칭 → 시세 조회 → PriceResult."""
        search_data = load_json_fixture("safe_jeonse", "search_result_success")
        house_list = load_json_fixture("safe_jeonse", "house_list_success")
        price_list = load_json_fixture("safe_jeonse", "price_area_list_success")

        http = make_mock_client(
            _safe_jeonse_handler(
                search_data=search_data,
                house_list_data=house_list,
                price_list_data=price_list,
            )
        )
        client = SafeJeonseClient(http)

        result = await client._do_fetch(villa_query)

        assert result is not None
        assert result.source == "safe_jeonse"
        assert result.price_type == "부동산원시세"
        # 77.79㎡ → lowerPrice=31200 만원 → 312,000,000원 (하한가 기준)
        assert result.price == 312_000_000

    @pytest.mark.asyncio
    async def test_do_fetch_no_house_list(self, villa_query):
        """소규모단지 목록 없음 → None."""
        http = make_mock_client(_safe_jeonse_handler())
        client = SafeJeonseClient(http)

        result = await client._do_fetch(villa_query)

        assert result is None

    @pytest.mark.asyncio
    async def test_do_fetch_no_building_name_match(self, villa_query):
        """건물명 매칭 실패 → None."""
        house_list = [{"APT_SEQ": "1", "APT_NAME": "다른빌라"}]
        http = make_mock_client(_safe_jeonse_handler(house_list_data=house_list))
        client = SafeJeonseClient(http)

        result = await client._do_fetch(villa_query)

        assert result is None

    @pytest.mark.asyncio
    async def test_do_fetch_missing_bjdong_code(self):
        """법정동코드 누락 → None."""
        address = ResolvedAddress(bjdong_code="", building_name="정현빌라")
        query = EnrichedPriceQuery(address=address, exclusive_area=80.0)

        http = make_mock_client(_safe_jeonse_handler())
        client = SafeJeonseClient(http)

        result = await client._do_fetch(query)

        assert result is None


# ────────────────────────────────────────────
# Tests: Health Check
# ────────────────────────────────────────────


class TestHealthCheck:
    """health_check 메서드 테스트."""

    @pytest.mark.asyncio
    async def test_health_check_success(self):
        http = make_mock_client(lambda r: httpx.Response(200))
        client = SafeJeonseClient(http)

        assert await client.health_check() is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self):
        def fail(r):
            raise httpx.ConnectError("refused")

        http = make_mock_client(fail)
        client = SafeJeonseClient(http)

        assert await client.health_check() is False


# ────────────────────────────────────────────
# Tests: 가격 변환
# ────────────────────────────────────────────


class TestPriceConversion:
    """가격 변환 로직 테스트."""

    @pytest.mark.asyncio
    async def test_price_unit_conversion(self):
        """만원 → 원 변환 검증."""
        price_list = [{"PRIV_AREA": "60.0", "avgPrice": 25200}]
        http = make_mock_client(_safe_jeonse_handler(price_list_data=price_list))
        client = SafeJeonseClient(http)

        result = await client._get_price("123", 60.0)

        # 25200만원 = 252,000,000원
        assert result["price"] == 25200 * 10_000
        assert result["price"] == 252_000_000

    @pytest.mark.asyncio
    async def test_price_string_with_comma(self):
        """콤마가 포함된 문자열 가격 처리."""
        price_list = [{"PRIV_AREA": "60.0", "avgPrice": "25,200"}]
        http = make_mock_client(_safe_jeonse_handler(price_list_data=price_list))
        client = SafeJeonseClient(http)

        result = await client._get_price("123", 60.0)

        assert result["price"] == 252_000_000
