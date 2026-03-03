"""HometaxClient 독립 테스트.

국세청 홈택스 기준시가 JSON API 로직을 Mock 기반으로 검증한다.
API 체인: R01 → R02 → R03 → R04 → R05 (법정동 경로)
         R06 → R01 → ... (도로명 경로)

실행법:
  uv run pytest tests/clients/test_hometax_client.py
"""

from __future__ import annotations

import json

import httpx
import pytest

from tests.clients.conftest import (
    HousingType,
    PriceSource,
    ResolvedAddress,
    EnrichedPriceQuery,
    load_json_fixture,
    make_mock_client,
)
from app.domains.checklist.utils.price.clients.hometax_client import HometaxClient

# ────────────────────────────────────────────
# Fixtures & helpers
# ────────────────────────────────────────────

FIXTURE_MAP = {
    "R01": "r01_search_buildings",
    "R02": "r02_building_dongs",
    "R03": "r03_building_floors",
    "R04": "r04_building_hos",
    "R05": "r05_standard_price",
    "R06": "r06_road_name",
}


def _make_handler(overrides: dict[str, str] | None = None):
    """
    actionId별 JSON fixture를 반환하는 mock handler를 생성한다.

    Input:
        overrides (dict[str, str] | None): 특정 API의 fixture 이름을 오버라이드

    Output:
        Callable[[httpx.Request], httpx.Response]: mock transport용 handler 함수

    Description:
        - FIXTURE_MAP에 정의된 actionId 접미사별로 해당 fixture를 반환한다.
        - overrides로 특정 API의 응답을 빈 결과 등으로 대체할 수 있다.
    """
    overrides = overrides or {}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for suffix, default_name in FIXTURE_MAP.items():
            if f"ATESFAAA023{suffix}" in url:
                fixture_name = overrides.get(suffix, default_name)
                data = load_json_fixture("hometax", fixture_name)
                return httpx.Response(
                    200,
                    text=json.dumps(data, ensure_ascii=False),
                    headers={"content-type": "application/json"},
                )
        return httpx.Response(404)

    return handler


def _make_query(
    bjdong_code: str = "1130510300",
    bonbun: str = "50",
    bubun: str = "8",
    building_name: str = "신화아트빌",
    ho: str | None = "101",
) -> EnrichedPriceQuery:
    """
    테스트용 EnrichedPriceQuery를 생성한다.

    Input:
        bjdong_code (str): 법정동코드 (기본값: "1130510300")
        bonbun (str): 본번 (기본값: "50")
        bubun (str): 부번 (기본값: "8")
        building_name (str): 건물명 (기본값: "신화아트빌")
        ho (str | None): 호 번호 (기본값: "101")

    Output:
        EnrichedPriceQuery: 테스트용 쿼리 객체

    Description:
        - 강북구 수유동 50-8 신화아트빌을 기본 주소로 사용한다.
    """
    addr = ResolvedAddress(
        road_address="서울특별시 강북구 한천로 1049",
        jibun_address="서울특별시 강북구 수유동 50-8",
        pnu_code="1130510300105000008",
        bjdong_code=bjdong_code,
        sigungu_code="11305",
        sido="서울특별시",
        sigungu="강북구",
        bjdong="수유동",
        bonbun=bonbun,
        bubun=bubun,
        building_name=building_name,
        dong="1",
        ho=ho,
    )
    return EnrichedPriceQuery(
        address=addr,
        housing_type=HousingType.OFFICETEL,
        exclusive_area=30.47,
        dong="1",
        ho=ho,
    )


# ────────────────────────────────────────────
# 속성 테스트
# ────────────────────────────────────────────


class TestHometaxClientProperties:
    def test_source_name(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client.source_name == "hometax"

    def test_source_enum(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client.source == PriceSource.HOMETAX

    def test_is_not_crawling(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client.is_crawling is False

    def test_base_url(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert "teht.hometax.go.kr" in client.base_url


# ────────────────────────────────────────────
# 주소키 추출 테스트
# ────────────────────────────────────────────


class TestExtractAddressKey:
    def test_extract_ld_cd_and_bunj(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        query = _make_query()
        key = client._extract_address_key(query.address)
        assert key["ld_cd"] == "1130510300"
        assert key["bunj"] == "50"
        assert key["ho"] == "8"
        assert key["building_name"] == "신화아트빌"


# ────────────────────────────────────────────
# R01 건물 검색 테스트
# ────────────────────────────────────────────


class TestSearchBuildings:
    @pytest.mark.asyncio
    async def test_search_returns_buildings(self):
        http = make_mock_client(_make_handler())
        client = HometaxClient(http)
        addr_key = {"ld_cd": "1130510300", "bunj": "50", "ho": "8"}
        result = await client._search_buildings(addr_key)
        assert len(result) == 1
        assert result[0]["kabSctrBldNo"] == 86729
        assert result[0]["kabSctrBldBlckAdr"] == "신화아트빌"

    @pytest.mark.asyncio
    async def test_search_empty(self):
        http = make_mock_client(_make_handler({"R01": "r01_empty"}))
        client = HometaxClient(http)
        result = await client._search_buildings(
            {"ld_cd": "0000000000", "bunj": "0", "ho": "0"}
        )
        assert result == []


# ────────────────────────────────────────────
# R06 도로명 검색 테스트
# ────────────────────────────────────────────


class TestSearchRoadName:
    @pytest.mark.asyncio
    async def test_search_road_name(self):
        http = make_mock_client(_make_handler())
        client = HometaxClient(http)
        result = await client._search_road_name("회기로")
        assert len(result) > 0
        first = result[0]
        assert "roadNmCd" in first
        assert "roadNm" in first


# ────────────────────────────────────────────
# R02 동 목록 테스트
# ────────────────────────────────────────────


class TestGetBuildingDongs:
    @pytest.mark.asyncio
    async def test_get_dongs(self):
        http = make_mock_client(_make_handler())
        client = HometaxClient(http)
        result = await client._get_building_dongs(86729)
        assert len(result) >= 1
        assert result[0]["kabSctrBldNo"] == 86729


# ────────────────────────────────────────────
# R03 층 목록 테스트
# ────────────────────────────────────────────


class TestGetBuildingFloors:
    @pytest.mark.asyncio
    async def test_get_floors(self):
        http = make_mock_client(_make_handler())
        client = HometaxClient(http)
        result = await client._get_building_floors(86729)
        assert len(result) == 4
        assert result[0]["kabSctrBldFlorNo"] == 1000000001
        assert result[0]["kabSctrBldFlorAdr"] == "지상층1"


# ────────────────────────────────────────────
# R04 호 목록 테스트
# ────────────────────────────────────────────


class TestGetBuildingHos:
    @pytest.mark.asyncio
    async def test_get_hos(self):
        http = make_mock_client(_make_handler())
        client = HometaxClient(http)
        result = await client._get_building_hos(86729, 1000000001)
        assert len(result) >= 1
        ho = result[0]
        assert ho["kabSctrBldHoNo"] == 1
        assert ho["kabSctrBldHoAdr"] == "101"
        assert ho["dplcYn"] == "N"


# ────────────────────────────────────────────
# R05 기준시가 테스트
# ────────────────────────────────────────────


class TestGetStandardPrice:
    @pytest.mark.asyncio
    async def test_get_prices(self):
        http = make_mock_client(_make_handler())
        client = HometaxClient(http)
        result = await client._get_standard_price(86729, 1000000001, 1)
        assert len(result) >= 1
        latest = max(result, key=lambda p: p.get("notcDt", ""))
        assert latest["notcDt"] == "20260101"
        assert latest["notcPrc"] == 4_452_000
        assert latest["bldTotaSfl"] == 30.47


# ────────────────────────────────────────────
# 건물/층/호 선택 로직 테스트
# ────────────────────────────────────────────


class TestSelectBuilding:
    def test_select_by_name(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        buildings = [
            {"kabSctrBldBlckAdr": "A빌딩", "kabSctrBldNo": 1},
            {"kabSctrBldBlckAdr": "신화아트빌", "kabSctrBldNo": 86729},
        ]
        result = client._select_building(buildings, "신화아트빌")
        assert result["kabSctrBldNo"] == 86729

    def test_select_first_when_no_match(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        buildings = [
            {"kabSctrBldBlckAdr": "A빌딩", "kabSctrBldNo": 1},
            {"kabSctrBldBlckAdr": "B빌딩", "kabSctrBldNo": 2},
        ]
        result = client._select_building(buildings, "없는건물")
        assert result["kabSctrBldNo"] == 1

    def test_select_empty(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        result = client._select_building([], "아무거나")
        assert result is None


class TestExtractFloorFromHo:
    """호 번호에서 층 유추 테스트. 반환값: (층 번호, 지하 여부)."""

    def test_three_digit_ho(self):
        """3자리 호수: 101 → ("1", False)."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client._extract_floor_from_ho("101") == ("1", False)
        assert client._extract_floor_from_ho("201") == ("2", False)
        assert client._extract_floor_from_ho("903") == ("9", False)

    def test_four_digit_ho(self):
        """4자리 호수: 1503 → ("15", False)."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client._extract_floor_from_ho("1503") == ("15", False)
        assert client._extract_floor_from_ho("1101") == ("11", False)
        assert client._extract_floor_from_ho("0101") == ("1", False)  # 앞 0 제거

    def test_with_suffix(self):
        """호수에 '호' 접미사가 있는 경우."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client._extract_floor_from_ho("101호") == ("1", False)
        assert client._extract_floor_from_ho("1503호") == ("15", False)

    def test_none_or_short(self):
        """None이거나 자릿수가 부족한 경우."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client._extract_floor_from_ho(None) == (None, False)
        assert client._extract_floor_from_ho("1") == (None, False)  # 1자리
        assert client._extract_floor_from_ho("B1") == (None, True)  # 숫자 1개지만 지하

    def test_basement_with_b_prefix(self):
        """지하층 B 접두사: B101 → ("1", True)."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client._extract_floor_from_ho("B101") == ("1", True)
        assert client._extract_floor_from_ho("b201") == ("2", True)  # 소문자도 인식
        assert client._extract_floor_from_ho("B1503") == ("15", True)

    def test_basement_with_korean(self):
        """지하층 한글 표기: 지하101 → ("1", True)."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        assert client._extract_floor_from_ho("지하101") == ("1", True)
        assert client._extract_floor_from_ho("지하101호") == ("1", True)


class TestSelectFloor:
    def test_select_ground_floor_by_number(self):
        """지상층 숫자로 매칭: target_floor="2", is_basement=False → "지상층2"."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        floors = [
            {"kabSctrBldFlorAdr": "지상층1", "kabSctrBldFlorNo": 1000000001},
            {"kabSctrBldFlorAdr": "지상층2", "kabSctrBldFlorNo": 1000000002},
            {"kabSctrBldFlorAdr": "지하층1", "kabSctrBldFlorNo": 2000000001},
        ]
        result = client._select_floor(floors, "2", is_basement=False)
        assert result["kabSctrBldFlorNo"] == 1000000002

    def test_select_basement_floor_by_number(self):
        """지하층 숫자로 매칭: target_floor="1", is_basement=True → "지하층1"."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        floors = [
            {"kabSctrBldFlorAdr": "지상층1", "kabSctrBldFlorNo": 1000000001},
            {"kabSctrBldFlorAdr": "지상층2", "kabSctrBldFlorNo": 1000000002},
            {"kabSctrBldFlorAdr": "지하층1", "kabSctrBldFlorNo": 2000000001},
            {"kabSctrBldFlorAdr": "지하층2", "kabSctrBldFlorNo": 2000000002},
        ]
        result = client._select_floor(floors, "1", is_basement=True)
        assert result["kabSctrBldFlorNo"] == 2000000001

        result = client._select_floor(floors, "2", is_basement=True)
        assert result["kabSctrBldFlorNo"] == 2000000002

    def test_select_first_default(self):
        """target_floor 없으면 첫 번째."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        floors = [
            {"kabSctrBldFlorAdr": "지상층1", "kabSctrBldFlorNo": 1000000001},
        ]
        result = client._select_floor(floors)
        assert result["kabSctrBldFlorNo"] == 1000000001

    def test_no_false_positive_basement_as_ground(self):
        """지하층 요청 시 지상층이 선택되지 않아야 함 (fallback 제외)."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        floors = [
            {"kabSctrBldFlorAdr": "지상층1", "kabSctrBldFlorNo": 1000000001},
            {"kabSctrBldFlorAdr": "지상층2", "kabSctrBldFlorNo": 1000000002},
        ]
        # 지하1층 요청했지만 지하층이 없으므로 fallback (첫 번째)
        result = client._select_floor(floors, "1", is_basement=True)
        assert result["kabSctrBldFlorNo"] == 1000000001  # fallback

    def test_partial_match_with_prefix(self):
        """부분 일치: prefix + 숫자가 모두 포함된 경우만 매칭."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        floors = [
            {"kabSctrBldFlorAdr": "지상층10", "kabSctrBldFlorNo": 1000000010},
            {"kabSctrBldFlorAdr": "지상층1", "kabSctrBldFlorNo": 1000000001},
        ]
        # "1"로 검색 시 "지상층1" 정확 매칭
        result = client._select_floor(floors, "1", is_basement=False)
        assert result["kabSctrBldFlorNo"] == 1000000001


class TestSelectHo:
    def test_select_exact_match(self):
        """정확 일치 우선."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        hos = [
            {"kabSctrBldHoAdr": "1101", "kabSctrBldHoNo": 11, "dplcYn": "N"},
            {"kabSctrBldHoAdr": "101", "kabSctrBldHoNo": 1, "dplcYn": "N"},
            {"kabSctrBldHoAdr": "102", "kabSctrBldHoNo": 2, "dplcYn": "N"},
        ]
        # "101" 정확 일치 → 1101이 아닌 101 선택
        result = client._select_ho(hos, "101")
        assert result["kabSctrBldHoNo"] == 1

    def test_select_with_suffix(self):
        """'호' 접미사 있어도 숫자 매칭."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        hos = [
            {"kabSctrBldHoAdr": "101호", "kabSctrBldHoNo": 1, "dplcYn": "N"},
            {"kabSctrBldHoAdr": "102호", "kabSctrBldHoNo": 2, "dplcYn": "N"},
        ]
        result = client._select_ho(hos, "102")
        assert result["kabSctrBldHoNo"] == 2

    def test_no_false_positive_partial_match(self):
        """부분 일치로 인한 오탐 방지: '101'이 '1101'에 매칭되지 않아야 함."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        hos = [
            {"kabSctrBldHoAdr": "1101", "kabSctrBldHoNo": 11, "dplcYn": "N"},
            {"kabSctrBldHoAdr": "201", "kabSctrBldHoNo": 2, "dplcYn": "N"},
        ]
        # "101"과 정확 매칭되는 것이 없으므로 첫 번째(fallback) 반환
        result = client._select_ho(hos, "101")
        assert result["kabSctrBldHoNo"] == 11  # fallback to first

    def test_select_first_default(self):
        """target_ho 없으면 첫 번째."""
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = HometaxClient(httpx.AsyncClient(transport=transport))
        hos = [
            {"kabSctrBldHoAdr": "101", "kabSctrBldHoNo": 1, "dplcYn": "N"},
        ]
        result = client._select_ho(hos)
        assert result["kabSctrBldHoNo"] == 1


# ────────────────────────────────────────────
# _do_fetch 통합 테스트
# ────────────────────────────────────────────


class TestDoFetch:
    """R01→R02→R03→R04→R05 전체 체인 검증."""

    @pytest.mark.asyncio
    async def test_full_chain_success(self):
        """법정동 경로 전체 체인 → 기준시가 4,452,000원."""
        http = make_mock_client(_make_handler())
        client = HometaxClient(http)
        query = _make_query()

        result = await client._do_fetch(query)

        assert result is not None
        assert result.source == "hometax"
        assert result.price_type == "국세청기준시가"
        assert result.price == 4_452_000
        assert result.raw_data["kabSctrBldNo"] == 86729
        assert result.raw_data["notcDt"] == "20260101"
        assert result.raw_data["bldTotaSfl"] == 30.47

    @pytest.mark.asyncio
    async def test_building_not_found_returns_none(self):
        """건물 검색 결과 없으면 None."""
        http = make_mock_client(_make_handler({"R01": "r01_empty"}))
        client = HometaxClient(http)
        query = _make_query(bjdong_code="0000000000", bonbun="0", bubun="0")

        result = await client._do_fetch(query)

        assert result is None

    @pytest.mark.asyncio
    async def test_no_floors_returns_none(self):
        """층 목록 없으면 None."""
        http = make_mock_client(_make_handler({"R03": "r01_empty"}))
        client = HometaxClient(http)
        query = _make_query()

        result = await client._do_fetch(query)

        assert result is None

    @pytest.mark.asyncio
    async def test_no_hos_returns_none(self):
        """호 목록 없으면 None."""
        http = make_mock_client(_make_handler({"R04": "r01_empty"}))
        client = HometaxClient(http)
        query = _make_query()

        result = await client._do_fetch(query)

        assert result is None

    @pytest.mark.asyncio
    async def test_no_prices_returns_none(self):
        """기준시가 없으면 None."""
        http = make_mock_client(_make_handler({"R05": "r01_empty"}))
        client = HometaxClient(http)
        query = _make_query()

        result = await client._do_fetch(query)

        assert result is None


# ────────────────────────────────────────────
# health_check 테스트
# ────────────────────────────────────────────


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_check_success(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                text=json.dumps(
                    {"resultMsg": {"result": "S"}, "roadNmAdrAdmDVOList": []}
                ),
                headers={"content-type": "application/json"},
            )

        http = make_mock_client(handler)
        client = HometaxClient(http)
        assert await client.health_check() is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self):
        def fail(r: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        http = make_mock_client(fail)
        client = HometaxClient(http)
        assert await client.health_check() is False
