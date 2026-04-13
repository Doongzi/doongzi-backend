"""PresaleClient 독립 테스트.

HUG(주택도시보증공사) 분양이력정보 API 요청·파싱 로직을 Mock 기반으로 검증한다.

테스트 실행법
  : uv run pytest tests/clients/test_presale_client.py -v
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

import dataclasses

from tests.clients.conftest import (
    EnrichedPriceQuery,
    HousingType,
    PriceSource,
    ResolvedAddress,
)
from app.domains.price.clients.presale_client import (
    PresaleClient,
    get_hug_area_code,
    SIDO_TO_HUG_AREA,
    HUG_AREA_NAMES,
)


# ────────────────────────────────────────────
# Fixture 로드
# ────────────────────────────────────────────

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "presale"


def load_xml_fixture(filename: str) -> str:
    """XML fixture 파일을 로드한다."""
    path = FIXTURES_DIR / filename
    return path.read_text(encoding="utf-8")


# ────────────────────────────────────────────
# Mock handler
# ────────────────────────────────────────────


def _presale_handler(xml_data: str):
    """HUG 분양이력정보 API 응답을 시뮬레이션하는 핸들러."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=xml_data, headers={"Content-Type": "text/xml"})

    return handler


def _empty_handler():
    """빈 응답 핸들러."""
    empty_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <response>
        <header>
            <resultCode>00</resultCode>
            <resultMsg>NORMAL SERVICE.</resultMsg>
        </header>
        <body>
            <items/>
        </body>
    </response>
    """
    return _presale_handler(empty_xml)


def _error_handler():
    """에러 응답 핸들러."""
    error_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <response>
        <header>
            <resultCode>99</resultCode>
            <resultMsg>SERVICE ERROR.</resultMsg>
        </header>
    </response>
    """
    return _presale_handler(error_xml)


def make_mock_client(handler) -> httpx.AsyncClient:
    """MockTransport 기반 AsyncClient를 생성한다."""
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport)


# ────────────────────────────────────────────
# Tests: 지역코드 변환
# ────────────────────────────────────────────


class TestGetHugAreaCode:
    """시군구코드 → HUG 지역코드 변환 검증."""

    @pytest.mark.parametrize(
        ("sigungu_code", "expected"),
        [
            # 서울 (11xxx → 01)
            ("11680", "01"),
            ("11650", "01"),
            # 부산 (26xxx → 02)
            ("26110", "02"),
            # 경기 (41xxx → 07)
            ("41135", "07"),
            # 강원특별자치도 (51xxx → 08)
            ("51110", "08"),
            # 전북특별자치도 (52xxx → 11)
            ("52110", "11"),
        ],
    )
    def test_valid_codes(self, sigungu_code: str, expected: str):
        """시군구코드 → HUG 지역코드 정상 변환."""
        assert get_hug_area_code(sigungu_code) == expected

    @pytest.mark.parametrize(
        "sigungu_code",
        ["", "1", "99999"],
    )
    def test_invalid_codes(self, sigungu_code: str):
        """잘못된 코드는 None 반환."""
        assert get_hug_area_code(sigungu_code) is None


class TestHugAreaMappings:
    """HUG 지역코드 매핑 검증."""

    def test_all_16_areas(self):
        """16개 지역 모두 매핑되어 있는지 확인."""
        assert len(HUG_AREA_NAMES) == 16
        for code in [
            "01",
            "02",
            "03",
            "04",
            "05",
            "06",
            "07",
            "08",
            "09",
            "10",
            "11",
            "12",
            "13",
            "14",
            "15",
            "16",
        ]:
            assert code in HUG_AREA_NAMES

    def test_sido_to_hug_completeness(self):
        """주요 시도코드가 모두 매핑되어 있는지 확인."""
        expected_sidos = [
            "11",
            "26",
            "27",
            "28",
            "29",
            "30",
            "31",
            "41",
            "42",
            "43",
            "44",
            "45",
            "46",
            "47",
            "48",
            "50",
        ]
        for sido in expected_sidos:
            assert sido in SIDO_TO_HUG_AREA


# ────────────────────────────────────────────
# Tests: 클라이언트 속성
# ────────────────────────────────────────────


class TestPresaleClientProperties:
    """PresaleClient 속성 검증."""

    def test_source_name(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = PresaleClient(
            httpx.AsyncClient(transport=transport), api_key="test-key"
        )
        assert client.source_name == "presale"
        assert client.source == PriceSource.PRESALE
        assert client.is_crawling is False

    def test_base_url(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        client = PresaleClient(
            httpx.AsyncClient(transport=transport), api_key="test-key"
        )
        assert "khug.or.kr" in client.base_url
        assert "infoDistributionHistory" in client.base_url


# ────────────────────────────────────────────
# Tests: XML 파싱
# ────────────────────────────────────────────


class TestParseXmlResponse:
    """XML 응답 파싱 검증."""

    def test_parse_valid_xml(self):
        """정상 XML 파싱."""
        xml = load_xml_fixture("presale_info.xml")
        result = PresaleClient._parse_xml_response(xml)

        assert result is not None
        assert len(result) == 3
        # 실제 HUG API 응답 기반 데이터
        assert result[0]["BSU_NM"] == "도곡삼호아파트 재건축정비사업"
        assert result[0]["SILT_PWN"] == "64764813"  # 총 분양금액 (만원) = 6,476억
        assert result[0]["TOT_HOCO"] == "308"  # 총 세대수

    def test_parse_empty_items(self):
        """빈 items."""
        xml = """<?xml version="1.0"?>
        <response>
            <header><resultCode>00</resultCode></header>
            <body><items/></body>
        </response>
        """
        result = PresaleClient._parse_xml_response(xml)
        assert result is None

    def test_parse_error_response(self):
        """에러 응답."""
        xml = """<?xml version="1.0"?>
        <response>
            <header><resultCode>99</resultCode></header>
        </response>
        """
        result = PresaleClient._parse_xml_response(xml)
        assert result is None

    def test_parse_invalid_xml(self):
        """잘못된 XML."""
        result = PresaleClient._parse_xml_response("not xml")
        assert result is None


# ────────────────────────────────────────────
# Tests: 건물명 매칭
# ────────────────────────────────────────────


class TestFindMatchingItem:
    """건물명/사업명 매칭 검증."""

    @pytest.fixture
    def client(self):
        transport = httpx.MockTransport(lambda r: httpx.Response(200))
        return PresaleClient(httpx.AsyncClient(transport=transport))

    @pytest.fixture
    def items(self):
        """실제 HUG API 응답 기반 테스트 데이터."""
        return [
            {
                "BSU_NM": "도곡삼호아파트 재건축정비사업",
                "AREA_DTL_DCD_NM": "서울 강남구",
                "SILT_PWN": "64764813",
                "TOT_HOCO": "308",
            },
            {
                "BSU_NM": "연신내 주거복합시설 신축공사(연신내 양우내안애 퍼스티지)",
                "AREA_DTL_DCD_NM": "서울 은평구",
                "SILT_PWN": "33213362",
                "TOT_HOCO": "260",
            },
            {
                "BSU_NM": "성내5재정비촉진구역 도시정비형 재개발정비사업(그란츠 리버파크)",
                "AREA_DTL_DCD_NM": "서울 강동구",
                "SILT_PWN": "52968339",
                "TOT_HOCO": "407",
            },
        ]

    def test_exact_match(self, client, items):
        """건물명 정확히 일치."""
        result = client._find_matching_item(items, "도곡삼호아파트", "강남구")
        assert result is not None
        assert "도곡삼호" in result["BSU_NM"]

    def test_partial_match(self, client, items):
        """건물명 부분 일치."""
        result = client._find_matching_item(items, "양우내안애", "은평구")
        assert result is not None
        assert "양우내안애" in result["BSU_NM"]

    def test_sigungu_priority(self, client, items):
        """시군구 일치 우선."""
        result = client._find_matching_item(items, "그란츠", "강동구")
        assert result is not None
        assert "강동" in result["AREA_DTL_DCD_NM"]

    def test_no_match(self, client, items):
        """매칭 없음."""
        result = client._find_matching_item(items, "존재하지않는아파트", "강남구")
        assert result is None

    def test_empty_building_name(self, client, items):
        """건물명 없으면 None."""
        result = client._find_matching_item(items, "", "강남구")
        assert result is None


class TestNormalizeName:
    """이름 정규화 검증."""

    def test_remove_spaces(self):
        result = PresaleClient._normalize_name("멀티 캠퍼스 아파트")
        assert result == "멀티캠퍼스아파트"

    def test_remove_special_chars(self):
        result = PresaleClient._normalize_name("래미안(강남)")
        assert "(" not in result
        assert ")" not in result

    def test_empty_string(self):
        result = PresaleClient._normalize_name("")
        assert result == ""


# ────────────────────────────────────────────
# Tests: 분양가 추출
# ────────────────────────────────────────────


class TestExtractPresalePrice:
    """분양가 추출 검증 (세대당 분양가 = 총액 / 세대수)."""

    def test_valid_price(self):
        """정상 분양가: 도곡삼호 (총 6,476억 / 308세대 ≈ 21억원)."""
        item = {"SILT_PWN": "64764813", "TOT_HOCO": "308"}
        result = PresaleClient._extract_presale_price(item)
        # 64,764,813만원 / 308 = 210,275.36만원 ≈ 21억원
        assert result == 2_102_753_668

    def test_price_with_comma(self):
        """쉼표 포함."""
        item = {"SILT_PWN": "64,764,813", "TOT_HOCO": "308"}
        result = PresaleClient._extract_presale_price(item)
        assert result == 2_102_753_668

    def test_no_price_field(self):
        """분양가 필드 없음."""
        result = PresaleClient._extract_presale_price({})
        assert result is None

    def test_no_tot_hoco(self):
        """세대수 필드 없음."""
        item = {"SILT_PWN": "60000000"}
        result = PresaleClient._extract_presale_price(item)
        assert result is None

    def test_zero_tot_hoco(self):
        """세대수가 0인 경우."""
        item = {"SILT_PWN": "60000000", "TOT_HOCO": "0"}
        result = PresaleClient._extract_presale_price(item)
        assert result is None

    def test_invalid_price(self):
        """잘못된 값."""
        item = {"SILT_PWN": "미정", "TOT_HOCO": "500"}
        result = PresaleClient._extract_presale_price(item)
        assert result is None


# ────────────────────────────────────────────
# Tests: 전체 흐름
# ────────────────────────────────────────────


class TestFetchPresaleList:
    """API 호출 검증."""

    @pytest.mark.asyncio
    async def test_fetch_success(self):
        """정상 조회."""
        xml = load_xml_fixture("presale_info.xml")
        http = make_mock_client(_presale_handler(xml))
        client = PresaleClient(http, api_key="test-key")

        result = await client._fetch_presale_list("01", "2024")

        assert result is not None
        assert len(result) == 3

    @pytest.mark.asyncio
    async def test_fetch_empty(self):
        """빈 결과."""
        http = make_mock_client(_empty_handler())
        client = PresaleClient(http, api_key="test-key")

        result = await client._fetch_presale_list("01", "2024")

        assert result is None

    @pytest.mark.asyncio
    async def test_fetch_error(self):
        """에러 응답."""
        http = make_mock_client(_error_handler())
        client = PresaleClient(http, api_key="test-key")

        result = await client._fetch_presale_list("01", "2024")

        assert result is None


class TestDoFetch:
    """_do_fetch 전체 흐름 검증."""

    @pytest.fixture
    def mock_client(self) -> PresaleClient:
        """XML fixture 기반 Mock 클라이언트."""
        xml = load_xml_fixture("presale_info.xml")
        http = make_mock_client(_presale_handler(xml))
        return PresaleClient(http, api_key="test-key")

    @pytest.fixture
    def base_address(self) -> ResolvedAddress:
        """기본 주소 객체 (서울 강남구 도곡동)."""
        return ResolvedAddress(
            road_address="서울특별시 강남구 도곡동",
            sigungu_code="11680",
            sigungu="강남구",
            building_name="도곡삼호",
        )

    @pytest.fixture
    def base_query(self, base_address: ResolvedAddress) -> EnrichedPriceQuery:
        """기본 쿼리 객체."""
        return EnrichedPriceQuery(
            address=base_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

    @pytest.mark.asyncio
    async def test_do_fetch_success(
        self, mock_client: PresaleClient, base_query: EnrichedPriceQuery
    ):
        """정상 조회 흐름."""
        result = await mock_client._do_fetch(base_query)

        assert result is not None
        assert result.source == "presale"
        assert result.price_type == "분양가격"
        # 64,764,813만원 / 308세대 = 210,275.36만원 ≈ 21억원
        assert result.price == 2_102_753_668

    @pytest.mark.asyncio
    async def test_do_fetch_no_area_code(
        self, mock_client: PresaleClient, base_query: EnrichedPriceQuery
    ):
        """지역코드 변환 실패."""
        # 잘못된 시군구 코드로 수정 (frozen dataclass이므로 replace 사용)
        new_address = dataclasses.replace(base_query.address, sigungu_code="99999")
        query = dataclasses.replace(base_query, address=new_address)

        result = await mock_client._do_fetch(query)

        assert result is None

    @pytest.mark.asyncio
    async def test_do_fetch_no_match(
        self, mock_client: PresaleClient, base_query: EnrichedPriceQuery
    ):
        """건물명 미매칭."""
        # 존재하지 않는 건물명으로 수정 (frozen dataclass이므로 replace 사용)
        new_address = dataclasses.replace(
            base_query.address, building_name="존재하지않는건물"
        )
        query = dataclasses.replace(base_query, address=new_address)

        result = await mock_client._do_fetch(query)

        assert result is None


# ────────────────────────────────────────────
# Tests: Health Check
# ────────────────────────────────────────────


class TestHealthCheck:
    """health_check 검증."""

    @pytest.mark.asyncio
    async def test_health_check_success(self):
        """정상 응답."""
        xml = load_xml_fixture("presale_info.xml")
        http = make_mock_client(_presale_handler(xml))
        client = PresaleClient(http, api_key="test-key")

        result = await client.health_check()

        assert result is True

    @pytest.mark.asyncio
    async def test_health_check_error(self):
        """에러 응답."""
        http = make_mock_client(_error_handler())
        client = PresaleClient(http, api_key="test-key")

        result = await client.health_check()

        assert result is False

    @pytest.mark.asyncio
    async def test_health_check_http_error(self):
        """HTTP 에러."""

        def error_handler(request):
            raise httpx.ConnectError("connection refused")

        http = make_mock_client(error_handler)
        client = PresaleClient(http, api_key="test-key")

        result = await client.health_check()

        assert result is False
