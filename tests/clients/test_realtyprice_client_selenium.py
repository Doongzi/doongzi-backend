"""RealtyPriceSeleniumClient 및 RealtyPriceSeleniumBot 단위 테스트.

Selenium 드라이버를 실제로 실행하지 않고,
유틸리티 메서드와 결과 빌더 로직을 검증한다.

실행법
    uv run pytest tests/clients/test_realtyprice_client_selenium.py -v
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from tests.clients.conftest import (
    EnrichedPriceQuery,
    HousingType,
    ResolvedAddress,
    load_json_fixture,
)


# Bot import를 조건부로 처리 (Selenium 미설치 환경 대비)
try:
    from app.domains.checklist.utils.price.clients.selenium_bot.realtyprice_bot import (
        ApartmentPriceResult,
        RealtyPriceSeleniumBot,
    )
    from app.domains.checklist.utils.price.clients.realtyprice_client_selenium import (
        RealtyPriceSeleniumClient,
    )

    SELENIUM_AVAILABLE = True
except ImportError:
    SELENIUM_AVAILABLE = False


pytestmark = pytest.mark.skipif(
    not SELENIUM_AVAILABLE,
    reason="Selenium 또는 관련 모듈 미설치",
)


# ────────────────────────────────────────────
# RealtyPriceSeleniumBot 유틸리티 테스트
# ────────────────────────────────────────────


class TestExtractInitialConsonant:
    """한글 초성 추출 테스트."""

    def test_ga(self):
        """'가' → 'ㄱ'."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("가") == "ㄱ"

    def test_na(self):
        """'나' → 'ㄴ'."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("나") == "ㄴ"

    def test_da(self):
        """'다' → 'ㄷ'."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("다") == "ㄷ"

    def test_te(self):
        """'테' → 'ㅌ'."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("테") == "ㅌ"

    def test_hee(self):
        """'희' → 'ㅎ'."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("희") == "ㅎ"

    def test_english(self):
        """영문자는 그대로 반환."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("A") == "A"

    def test_empty(self):
        """빈 문자열은 그대로 반환."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("") == ""

    def test_double_consonant(self):
        """쌍자음 초성: '빠' → 'ㅃ'."""
        assert RealtyPriceSeleniumBot._extract_initial_consonant("빠") == "ㅃ"


class TestExtractRoadName:
    """도로명 추출 테스트."""

    def test_standard_ro(self):
        """테헤란로."""
        result = RealtyPriceSeleniumBot._extract_road_name(
            "서울특별시 강남구 테헤란로 212"
        )
        assert result == "테헤란로"

    def test_standard_gil(self):
        """가로수길."""
        result = RealtyPriceSeleniumBot._extract_road_name(
            "서울특별시 강남구 가로수길 12"
        )
        assert result == "가로수길"

    def test_standard_daero(self):
        """국회대로."""
        result = RealtyPriceSeleniumBot._extract_road_name(
            "서울특별시 영등포구 국회대로 750"
        )
        assert result == "국회대로"

    def test_road_with_number(self):
        """언주로30길."""
        result = RealtyPriceSeleniumBot._extract_road_name(
            "서울특별시 강남구 언주로30길 17"
        )
        assert result == "언주로30길"

    def test_dogok_ro(self):
        """도곡로."""
        result = RealtyPriceSeleniumBot._extract_road_name(
            "서울특별시 강남구 도곡로 407"
        )
        assert result == "도곡로"

    def test_empty(self):
        """빈 문자열."""
        result = RealtyPriceSeleniumBot._extract_road_name("")
        assert result == ""

    def test_fallback_short(self):
        """짧은 주소 (Fallback)."""
        result = RealtyPriceSeleniumBot._extract_road_name("서울시 강남구")
        # 대로/로/길이 없으면 빈 문자열 또는 원본 반환
        assert result in ["강남구", "서울시 강남구", ""]


class TestParsePrice:
    """가격 파싱 테스트."""

    def test_billion(self):
        """11억 5800만."""
        assert RealtyPriceSeleniumBot._parse_price("1,158,000,000") == 1_158_000_000

    def test_hundred_million(self):
        """7억 8000만."""
        assert RealtyPriceSeleniumBot._parse_price("780,000,000") == 780_000_000

    def test_no_comma(self):
        """콤마 없는 숫자."""
        assert RealtyPriceSeleniumBot._parse_price("580000000") == 580_000_000

    def test_empty(self):
        """빈 문자열."""
        assert RealtyPriceSeleniumBot._parse_price("") == 0

    def test_with_unit(self):
        """단위 포함 (원)."""
        assert RealtyPriceSeleniumBot._parse_price("1,158,000,000원") == 1_158_000_000


class TestParseArea:
    """면적 파싱 테스트."""

    def test_standard(self):
        """147.21㎡."""
        assert RealtyPriceSeleniumBot._parse_area("147.21") == 147.21

    def test_with_unit(self):
        """단위 포함."""
        assert RealtyPriceSeleniumBot._parse_area("147.21㎡") == 147.21

    def test_integer(self):
        """정수."""
        assert RealtyPriceSeleniumBot._parse_area("84") == 84.0

    def test_empty(self):
        """빈 문자열."""
        assert RealtyPriceSeleniumBot._parse_area("") == 0.0


# ────────────────────────────────────────────
# RealtyPriceSeleniumClient 테스트
# ────────────────────────────────────────────


class TestRealtyPriceSeleniumClientProperties:
    """클라이언트 속성 테스트."""

    def test_source_name(self):
        client = RealtyPriceSeleniumClient()
        assert client.source_name == "realtyprice_selenium"

    def test_is_crawling(self):
        client = RealtyPriceSeleniumClient()
        assert client.is_crawling is True


class TestBuildPriceResult:
    """결과 빌더 테스트."""

    def setup_method(self):
        self.client = RealtyPriceSeleniumClient()
        fixture = load_json_fixture("realtyprice_selenium", "price_result.json")
        self.results = [
            ApartmentPriceResult(
                notice_date=r["notice_date"],
                apt_name=r["apt_name"],
                dong=r["dong"],
                ho=r["ho"],
                exclusive_area=r["exclusive_area"],
                price=r["price"],
            )
            for r in fixture["results"]
        ]

    def _make_query(
        self, exclusive_area: float, dong: str | None = None, ho: str | None = None
    ) -> EnrichedPriceQuery:
        address = ResolvedAddress(
            road_address="서울특별시 강남구 도곡로 407",
            sido="서울특별시",
            sigungu="강남구",
            building_name="도곡푸르지오",
            dong=dong,
            ho=ho,
        )
        return EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=exclusive_area,
            dong=dong,
            ho=ho,
        )

    def test_match_by_dong_ho(self):
        """동/호 지정 시 해당 호수 선택 (면적 무관)."""
        query = self._make_query(84.0, dong="102", ho="701")  # 84㎡ 요청, 701호 지정
        result = self.client._build_price_result(self.results, query)

        # 701호는 147.21㎡이지만 동/호 일치로 선택됨
        assert result is not None
        assert result.price == 1_158_000_000
        assert result.raw_data["ho"] == "701"
        assert result.raw_data["exclusive_area"] == 147.21

    def test_match_by_area_no_dong_ho(self):
        """동/호 미지정 시 면적 매칭."""
        query = self._make_query(84.0)  # 동/호 미지정
        result = self.client._build_price_result(self.results, query)

        # 84㎡에 가장 가까운 84.95㎡(702호) 선택
        assert result is not None
        assert result.price == 780_000_000
        assert result.raw_data["ho"] == "702"
        assert result.raw_data["exclusive_area"] == 84.95

    def test_match_60_no_dong_ho(self):
        """60㎡ → 59.97㎡ 매칭 (동/호 미지정)."""
        query = self._make_query(60.0)
        result = self.client._build_price_result(self.results, query)

        assert result is not None
        assert result.price == 580_000_000
        assert result.raw_data["ho"] == "703"

    def test_latest_year_priority(self):
        """최신 연도 우선 선택."""
        query = self._make_query(147.0, dong="102", ho="701")
        result = self.client._build_price_result(self.results, query)

        # 2024년(11억)이 아닌 2025년(11.58억) 선택
        assert result is not None
        assert result.price == 1_158_000_000
        assert result.raw_data["notice_date"] == "2025.1.1"

    def test_empty_results(self):
        """빈 결과."""
        query = self._make_query(84.0)
        result = self.client._build_price_result([], query)

        assert result is None


class TestSyncFetchValidation:
    """_sync_fetch 입력 검증 테스트."""

    def setup_method(self):
        self.client = RealtyPriceSeleniumClient()

    def test_missing_sido(self):
        """시도 없음."""
        address = ResolvedAddress(
            road_address="도곡로 407",
            sigungu="강남구",
            building_name="도곡푸르지오",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

        result = self.client._sync_fetch(query)
        assert result is None

    def test_missing_sigungu(self):
        """시군구 없음."""
        address = ResolvedAddress(
            road_address="도곡로 407",
            sido="서울특별시",
            building_name="도곡푸르지오",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

        result = self.client._sync_fetch(query)
        assert result is None

    def test_missing_road_address(self):
        """도로명주소 없음."""
        address = ResolvedAddress(
            sido="서울특별시",
            sigungu="강남구",
            building_name="도곡푸르지오",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

        result = self.client._sync_fetch(query)
        assert result is None

    def test_missing_building_name(self):
        """건물명 없음."""
        address = ResolvedAddress(
            road_address="서울특별시 강남구 도곡로 407",
            sido="서울특별시",
            sigungu="강남구",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

        result = self.client._sync_fetch(query)
        assert result is None


class TestFetchPriceAsync:
    """fetch_price 비동기 래퍼 테스트."""

    @pytest.mark.asyncio
    async def test_fetch_price_with_mock(self):
        """Mock 봇으로 fetch_price 테스트."""
        client = RealtyPriceSeleniumClient()

        # Mock 결과 생성
        mock_results = [
            ApartmentPriceResult(
                notice_date="2025.1.1",
                apt_name="도곡푸르지오",
                dong="102",
                ho="701",
                exclusive_area=84.95,
                price=780_000_000,
            )
        ]

        address = ResolvedAddress(
            road_address="서울특별시 강남구 도곡로 407",
            sido="서울특별시",
            sigungu="강남구",
            building_name="도곡푸르지오",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
            dong="102",
            ho="701",
        )

        # Bot.search를 Mock
        with patch.object(
            RealtyPriceSeleniumBot, "search", return_value=mock_results
        ):
            result = await client.fetch_price(query)

        assert result is not None
        assert result.price == 780_000_000
        assert result.source == "realtyprice_selenium"

    @pytest.mark.asyncio
    async def test_fetch_price_exception(self):
        """예외 발생 시 None 반환."""
        client = RealtyPriceSeleniumClient()

        address = ResolvedAddress(
            road_address="서울특별시 강남구 도곡로 407",
            sido="서울특별시",
            sigungu="강남구",
            building_name="도곡푸르지오",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

        # Bot.search에서 예외 발생
        with patch.object(
            RealtyPriceSeleniumBot, "search", side_effect=Exception("Driver error")
        ):
            result = await client.fetch_price(query)

        assert result is None


class TestHealthCheck:
    """health_check 테스트.

    Note:
        httpx.AsyncClient의 async context manager mock이 복잡하므로
        실제 health_check는 통합 테스트에서 검증한다.
    """

    def test_health_check_method_exists(self):
        """health_check 메서드가 존재한다."""
        client = RealtyPriceSeleniumClient()
        assert hasattr(client, "health_check")
        assert callable(client.health_check)
