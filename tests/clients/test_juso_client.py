"""JusoClient 독립 테스트.

행정안전부 주소 API (Juso API) 요청·파싱·PNU 조립 로직을 Mock 기반으로 검증한다.
"""

from __future__ import annotations

import httpx
import pytest

from tests.clients.conftest import load_json_fixture, make_mock_client
from app.domains.checklist.utils.price.clients.juso_client import JusoClient


# ────────────────────────────────────────────
# Mock handler
# ────────────────────────────────────────────


def _juso_handler(search_data: dict, coord_data: dict):
    """Juso API 응답 시뮬레이션."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "addrLinkApi" in url:
            return httpx.Response(200, json=search_data)
        elif "addrCoordApi" in url:
            return httpx.Response(200, json=coord_data)
        return httpx.Response(404)

    return handler


# ────────────────────────────────────────────
# Tests
# ────────────────────────────────────────────


class TestSearchAddress:
    @pytest.mark.asyncio
    async def test_search_address_success(self):
        """주소 검색 성공 → 첫 번째 결과 반환."""
        search_data = load_json_fixture("juso", "search_address")
        http = make_mock_client(_juso_handler(search_data, {}))
        client = JusoClient(http, api_key="test-key")

        result = await client._search_address("서울 강남구 테헤란로 212")

        assert result["roadAddr"] == "서울특별시 강남구 테헤란로 212"
        assert result["admCd"] == "1168010100"
        assert result["bdNm"] == "멀티캠퍼스"

    @pytest.mark.asyncio
    async def test_search_address_error_code(self):
        """API 에러 코드 → AddressResolutionError."""
        from app.domains.checklist.utils.price.exceptions import AddressResolutionError

        error_data = {
            "results": {
                "common": {"errorCode": "-999", "errorMessage": "잘못된 요청"},
                "juso": [],
            }
        }
        http = make_mock_client(_juso_handler(error_data, {}))
        client = JusoClient(http, api_key="test-key")

        with pytest.raises(AddressResolutionError, match="잘못된 요청"):
            await client._search_address("잘못된주소")

    @pytest.mark.asyncio
    async def test_search_address_no_result(self):
        """검색 결과 없음 → AddressResolutionError."""
        from app.domains.checklist.utils.price.exceptions import AddressResolutionError

        no_result = {
            "results": {
                "common": {"errorCode": "0", "errorMessage": "정상"},
                "juso": [],
            }
        }
        http = make_mock_client(_juso_handler(no_result, {}))
        client = JusoClient(http, api_key="test-key")

        with pytest.raises(AddressResolutionError, match="검색 결과 없음"):
            await client._search_address("존재하지않는주소 1234")


class TestGetCoordInfo:
    @pytest.mark.asyncio
    async def test_get_coord_info_success(self):
        coord_data = load_json_fixture("juso", "coord_info")
        http = make_mock_client(_juso_handler({}, coord_data))
        client = JusoClient(http, api_key="test-key")

        result = await client._get_coord_info(
            "1168010100", "116804163350", "0", "212", "0"
        )

        assert result.get("entX") == "127.040278"

    @pytest.mark.asyncio
    async def test_get_coord_info_http_error(self):
        """좌표 API 실패 → 빈 dict."""

        def fail(r):
            raise httpx.ConnectError("refused")

        http = make_mock_client(fail)
        client = JusoClient(http, api_key="test-key")

        result = await client._get_coord_info(
            "1168010100", "116804163350", "0", "212", "0"
        )

        assert result == {}


class TestBuildResolvedAddress:
    """PNU 코드 조립 및 ResolvedAddress 생성 검증."""

    def setup_method(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        self.client = JusoClient(
            httpx.AsyncClient(transport=transport), api_key="test-key"
        )

    def test_pnu_code_assembly(self):
        """PNU = 법정동코드(10) + 산여부(1) + 본번(4) + 부번(4) = 19자리."""
        search = {
            "roadAddr": "서울특별시 강남구 테헤란로 212",
            "jibunAddr": "서울특별시 강남구 역삼동 718-2",
            "admCd": "1168010100",
            "lnbrMnnm": "718",
            "lnbrSlno": "2",
            "mtYn": "0",
            "siNm": "서울특별시",
            "sggNm": "강남구",
            "emdNm": "역삼동",
            "bdNm": "멀티캠퍼스",
        }
        coord = {}

        result = self.client._build_resolved_address(search, coord, "101", "301")

        # PNU: 1168010100 + 1(비산) + 0718 + 0002 = 1168010100107180002
        assert result.pnu_code == "1168010100107180002"
        assert len(result.pnu_code) == 19
        assert result.road_address == "서울특별시 강남구 테헤란로 212"
        assert result.building_name == "멀티캠퍼스"
        assert result.dong == "101"
        assert result.ho == "301"

    def test_pnu_mountain_flag(self):
        """mtYn=1 → 산지 플래그 '2'."""
        search = {
            "roadAddr": "test",
            "jibunAddr": "test",
            "admCd": "1168010100",
            "lnbrMnnm": "1",
            "lnbrSlno": "0",
            "mtYn": "1",  # 산
        }

        result = self.client._build_resolved_address(search, {}, None, None)

        # PNU: 1168010100 + 2(산) + 0001 + 0000
        assert result.pnu_code[10] == "2"

    def test_sigungu_code_extraction(self):
        """법정동코드 앞 5자리 → 시군구코드."""
        search = {
            "admCd": "1168010100",
            "lnbrMnnm": "0",
            "lnbrSlno": "0",
            "mtYn": "0",
        }

        result = self.client._build_resolved_address(search, {}, None, None)

        assert result.sigungu_code == "11680"


class TestResolveFullFlow:
    @pytest.mark.asyncio
    async def test_resolve_success(self):
        """resolve() 전체 흐름."""
        search_data = load_json_fixture("juso", "search_address")
        coord_data = load_json_fixture("juso", "coord_info")
        http = make_mock_client(_juso_handler(search_data, coord_data))
        client = JusoClient(http, api_key="test-key")

        result = await client.resolve("서울 강남구 테헤란로 212", dong="101", ho="301")

        assert result.road_address == "서울특별시 강남구 테헤란로 212"
        assert result.bjdong_code == "1168010100"
        assert result.sigungu_code == "11680"
        assert result.building_name == "멀티캠퍼스"
        assert result.dong == "101"
        assert result.ho == "301"
        assert len(result.pnu_code) == 19


class TestHealthCheck:
    @pytest.mark.asyncio
    async def test_health_check_success(self):
        http = make_mock_client(lambda r: httpx.Response(200))
        client = JusoClient(http, api_key="test-key")
        assert await client.health_check() is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self):
        def fail(r):
            raise httpx.ConnectError("refused")

        http = make_mock_client(fail)
        client = JusoClient(http, api_key="test-key")
        assert await client.health_check() is False
