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


def _rtech_handler(apt_list_data: list, price_list_data: list):
    """R-Tech API 응답 시뮬레이션 핸들러.

    실제 R-Tech API:
    - /land/landMap.do: 세션 초기화
    - /Addr/getAptList.do: 아파트 리스트 조회
    - /land/getAreaPriceList.do: 시세 조회
    """

    def handler(request: httpx.Request) -> httpx.Response:
        # 실제 HTTP 요청을 가로채어 가짜 응답을 반환하는 내부 함수
        url = str(request.url)
        if "/land/landMap.do" in url:  # 세션 초기화
            return httpx.Response(200, text="<html>session</html>")
        elif "/Addr/getAptList.do" in url:  # 아파트 리스트 조회
            return httpx.Response(200, json=apt_list_data)
        elif "/land/getAreaPriceList.do" in url:  # 시세 조회
            return httpx.Response(200, json=price_list_data)
        return httpx.Response(404)

    return handler


# ────────────────────────────────────────────
# Tests
# ────────────────────────────────────────────


class TestRtechClientProperties:
    def test_source_name(self):
        # 모든 요청에 200 응답을 반환하는 MockTransport 생성
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        # MockTransport를 사용하는 AsyncClient를 주입하여 RtechClient 생성
        client = RtechClient(httpx.AsyncClient(transport=transport))
        assert client.source_name == "rtech"
        assert client.source == PriceSource.RTECH
        assert client.is_crawling is True


class TestGetAptList:
    @pytest.mark.asyncio
    async def test_get_apt_list_success(self):
        """아파트 리스트 조회 성공."""
        apt_list = load_json_fixture("rtech", "apt_list_success")
        http = make_mock_client(_rtech_handler(apt_list, []))
        client = RtechClient(http)

        # 특정 지역 코드로 아파트 리스트 조회
        result = await client._get_apt_list("11680", "10100")

        # 2개 결과 반환 확인
        assert len(result) == 2
        # 첫 번째 항목 SEQ 확인
        assert result[0]["SEQ"] == "12345"
        # 첫 번째 항목 이름 확인
        assert result[0]["APT_NAME"] == "멀티캠퍼스"

    @pytest.mark.asyncio
    async def test_get_apt_list_empty(self):
        """아파트 리스트 없음."""
        http = make_mock_client(_rtech_handler([], []))
        client = RtechClient(http)
        # 존재하지 않는 코드 조회
        result = await client._get_apt_list("99999", "99999")
        # 빈 리스트 반환 확인
        assert result == []


class TestFindAptByName:
    def test_exact_match(self):
        """정확히 일치하는 건물명."""
        # 테스트용 아파트 리스트
        apt_list = [
            {"SEQ": "1", "APT_NAME": "역삼아파트"},
            {"SEQ": "2", "APT_NAME": "멀티캠퍼스"},
        ]
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RtechClient(httpx.AsyncClient(transport=transport))

        # 정확히 일치하는 이름 검색
        result = client._find_apt_by_name(apt_list, "멀티캠퍼스")
        # 결과 존재 확인
        assert result is not None
        # 올바른 항목 선택 확인
        assert result["SEQ"] == "2"

    def test_partial_match(self):
        """부분 일치하는 건물명."""
        apt_list = [
            {"SEQ": "1", "APT_NAME": "멀티캠퍼스 역삼"},
        ]
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RtechClient(httpx.AsyncClient(transport=transport))

        # 부분 문자열 검색
        result = client._find_apt_by_name(apt_list, "멀티캠퍼스")

        assert result is not None
        assert result["SEQ"] == "1"

    def test_no_match(self):
        """일치하는 건물명 없음."""
        apt_list = [
            {"SEQ": "1", "APT_NAME": "역삼아파트"},
        ]
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RtechClient(httpx.AsyncClient(transport=transport))

        # 존재하지 않는 이름 검색
        result = client._find_apt_by_name(apt_list, "삼성아파트")

        # None 반환 확인
        assert result is None

    def test_empty_building_name(self):
        """건물명 없으면 첫 번째 반환."""
        apt_list = [
            {"SEQ": "1", "APT_NAME": "역삼아파트"},
            {"SEQ": "2", "APT_NAME": "멀티캠퍼스"},
        ]
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = RtechClient(httpx.AsyncClient(transport=transport))

        # 빈 문자열 전달
        result = client._find_apt_by_name(apt_list, "")

        # 첫 번째 항목 반환 확인
        assert result is not None
        assert result["SEQ"] == "1"


class TestFindClosestArea:
    def test_closest_area_selected(self):
        """전용면적 가장 근접한 항목 선택."""
        price_list = [
            {"PYONG": "60.0", "OUT_PRICE": 10000},
            {"PYONG": "84.5", "OUT_PRICE": 13000},
            {"PYONG": "115.0", "OUT_PRICE": 16000},
        ]
        # 84.0과 가장 가까운 면적 선택
        result = RtechClient._find_closest_area(price_list, 84.0)

        # 84.5가 선택되었는지 확인
        assert result is not None
        assert result["PYONG"] == "84.5"

    def test_empty_list(self):
        """빈 리스트 → None."""
        # 빈 리스트면 None 반환
        assert RtechClient._find_closest_area([], 84.0) is None

    def test_missing_pyong_field(self):
        """PYONG 필드 없는 항목 무시."""
        price_list = [
            {"OUT_PRICE": 10000},  # PYONG 없음
            {"PYONG": "84.5", "OUT_PRICE": 13000},
        ]
        # PYONG 없는 항목은 무시되어야 함
        result = RtechClient._find_closest_area(price_list, 84.0)

        assert result is not None
        assert result["PYONG"] == "84.5"


class TestDoFetch:
    # 전체 fetch 흐름 통합 테스트
    @pytest.mark.asyncio
    async def test_do_fetch_full_flow(self, sample_query):
        """전체 흐름: 아파트 검색 -> 시세 조회 -> PriceResult."""
        # 아파트 리스트 FIXTURE 로드
        apt_list = load_json_fixture("rtech", "apt_list_success")
        # 시세 FIXTURE 로드
        price_list = load_json_fixture("rtech", "price_list_success")
        # Mock HTTP 클라이언트 생성
        http = make_mock_client(_rtech_handler(apt_list, price_list))
        client = RtechClient(http)

        # 전체 FETCH 수행
        result = await client._do_fetch(sample_query)

        # 결과 존재 확인
        assert result is not None
        # SOURCE 확인
        assert result.source == "rtech"
        # 가격 타입 확인
        assert result.price_type == "부동산원시세"
        # 84.95가 84에 가장 가까움 -> OUT_PRICE=130000 만원 -> 1,300,000,000원
        assert result.price == 1_300_000_000

    @pytest.mark.asyncio
    async def test_do_fetch_no_apt_list(self, sample_query):
        """아파트 리스트 없음 -> None."""
        http = make_mock_client(_rtech_handler([], []))
        client = RtechClient(http)

        result = await client._do_fetch(sample_query)

        assert result is None


class TestHealthCheck:
    """health_check 메서드 테스트"""

    @pytest.mark.asyncio
    async def test_health_check_success(self):
        # 항상 200 반환
        http = make_mock_client(lambda r: httpx.Response(200))
        client = RtechClient(http)
        # True 반환 확인
        assert await client.health_check() is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self):
        def fail(r):
            # 연결 에러 강제 발생.
            raise httpx.ConnectError("refused")

        http = make_mock_client(fail)
        client = RtechClient(http)
        # 예외 발생 시 false 반환 확인.
        assert await client.health_check() is False
