"""RealtyPriceSeleniumClient 통합 테스트.

실제 realtyprice.kr 사이트에 접속하여 공동주택 공시가격을 조회한다.

실행 방법:
    uv run pytest tests/clients/test_realtyprice_selenium_integration.py -v -m integration

환경 요구사항:
    - Chrome 브라우저 설치
    - 인터넷 연결
    - selenium, webdriver-manager 패키지 설치
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from tests.clients.conftest import (
    EnrichedPriceQuery,
    HousingType,
    ResolvedAddress,
)


# Selenium import를 조건부로 처리
try:
    from app.domains.checklist.utils.price.clients.selenium_bot.realtyprice_bot import (
        RealtyPriceSeleniumBot,
    )
    from app.domains.checklist.utils.price.clients.realtyprice_client_selenium import (
        RealtyPriceSeleniumClient,
    )

    SELENIUM_AVAILABLE = True
except ImportError:
    SELENIUM_AVAILABLE = False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not SELENIUM_AVAILABLE,
        reason="Selenium 또는 관련 모듈 미설치",
    ),
]


# ────────────────────────────────────────────
# Test Fixtures
# ────────────────────────────────────────────


@pytest.fixture
def raemian_dogok_address() -> ResolvedAddress:
    """래미안도곡카운티 주소 (실제 존재하는 단지)."""
    return ResolvedAddress(
        road_address="서울특별시 강남구 도곡로 113",
        jibun_address="서울특별시 강남구 도곡동 538-3",
        pnu_code="1168010500105380003",
        bjdong_code="1168010500",
        sigungu_code="11680",
        sido="서울특별시",
        sigungu="강남구",
        bjdong="도곡동",
        bonbun="538",
        bubun="3",
        building_name="래미안도곡카운티",
        dong="101",
        ho="101",
    )


@pytest.fixture
def raemian_dogok_query(raemian_dogok_address) -> EnrichedPriceQuery:
    """래미안도곡카운티 조회 쿼리."""
    return EnrichedPriceQuery(
        address=raemian_dogok_address,
        housing_type=HousingType.APARTMENT,
        exclusive_area=84.0,
        dong="101",
        ho="101",
    )


# ────────────────────────────────────────────
# Bot Integration Tests
# ────────────────────────────────────────────


class TestRealtyPriceSeleniumBotIntegration:
    """RealtyPriceSeleniumBot 통합 테스트."""

    def test_search_raemian_dogok(self):
        """래미안도곡카운티 조회 - 실제 결과 검증."""
        bot = RealtyPriceSeleniumBot(headless=True)
        results = bot.search(
            sido="서울특별시",
            sigungu="강남구",
            road_address="서울특별시 강남구 도곡로 113",
            building_name="래미안도곡카운티",
            dong=None,
            ho=None,
        )

        # 실제 결과가 있어야 함
        assert results is not None, "results가 None입니다"
        assert len(results) > 0, "조회 결과가 비어있습니다"

        # 첫 번째 결과 검증
        first = results[0]
        assert first.price > 0, f"가격이 0입니다: {first}"
        assert first.exclusive_area > 0, f"전용면적이 0입니다: {first}"
        assert first.apt_name, "단지명이 비어있습니다"

        # 결과 출력 (디버깅용)
        print(f"\n조회 결과: {len(results)}건")
        for r in results[:3]:
            print(
                f"  {r.apt_name} {r.dong}동 {r.ho}호: {r.price:,}원 ({r.exclusive_area}㎡)"
            )

    def test_search_with_dong_ho(self):
        """동/호 지정 조회."""
        bot = RealtyPriceSeleniumBot(headless=True)
        results = bot.search(
            sido="서울특별시",
            sigungu="강남구",
            road_address="서울특별시 강남구 도곡로 113",
            building_name="래미안도곡카운티",
            dong="101",
            ho=None,
        )

        # 결과가 있어야 함
        assert results is not None
        # 동 지정 시 더 적은 결과
        if results:
            assert all(r.price > 0 for r in results)
            print(f"\n동 지정 조회 결과: {len(results)}건")


class TestExtractRoadNameIntegration:
    """도로명 추출 통합 테스트."""

    @pytest.mark.parametrize(
        "road_address,expected",
        [
            ("서울특별시 강남구 테헤란로 212", "테헤란로"),
            ("서울특별시 강남구 가로수길 12", "가로수길"),
            ("서울특별시 강남구 도곡로 407", "도곡로"),
            ("서울특별시 강남구 언주로30길 17", "언주로30길"),
            ("서울특별시 영등포구 국회대로 750", "국회대로"),
            ("경기도 성남시 분당구 판교역로 235", "판교역로"),
        ],
    )
    def test_extract_road_name_various(self, road_address: str, expected: str):
        """다양한 도로명 추출."""
        result = RealtyPriceSeleniumBot._extract_road_name(road_address)
        assert result == expected


class TestExtractInitialConsonantIntegration:
    """초성 추출 통합 테스트."""

    @pytest.mark.parametrize(
        "road_name,expected",
        [
            ("도곡로", "ㄷ"),
            ("테헤란로", "ㅌ"),
            ("가로수길", "ㄱ"),
            ("언주로", "ㅇ"),
            ("판교역로", "ㅍ"),
        ],
    )
    def test_initial_consonant_for_roads(self, road_name: str, expected: str):
        """도로명 첫 글자 초성 추출."""
        result = RealtyPriceSeleniumBot._extract_initial_consonant(road_name[0])
        assert result == expected


# ────────────────────────────────────────────
# Client Integration Tests
# ────────────────────────────────────────────


class TestRealtyPriceSeleniumClientIntegration:
    """RealtyPriceSeleniumClient 통합 테스트."""

    @pytest.mark.asyncio
    async def test_fetch_price_raemian_dogok(self, raemian_dogok_query):
        """래미안도곡카운티 공시가격 조회 - 실제 결과 검증."""
        client = RealtyPriceSeleniumClient(headless=True)
        result = await client.fetch_price(raemian_dogok_query)

        # 실제 결과가 있어야 함
        assert result is not None, "조회 결과가 None입니다"
        assert result.price > 0, f"가격이 0입니다: {result.price}"
        assert result.price_type == "공동주택공시가격"
        assert result.source == "realtyprice_selenium"
        assert result.raw_data.get("method") == "selenium"

        # 결과 출력
        print(f"\n공시가격: {result.price:,}원")
        print(f"전용면적: {result.raw_data.get('exclusive_area')}㎡")
        print(f"기준일: {result.raw_data.get('notice_date')}")

    @pytest.mark.asyncio
    async def test_health_check(self):
        """사이트 접근 가능 여부 확인."""
        client = RealtyPriceSeleniumClient()
        result = await client.health_check()

        # 인터넷 연결이 있으면 True
        assert result is True


# ────────────────────────────────────────────
# Manual Test Runner
# ────────────────────────────────────────────


async def manual_test():
    """수동 테스트 실행."""
    logging.basicConfig(level=logging.INFO)

    print("=" * 60)
    print("RealtyPrice Selenium 통합 테스트")
    print("=" * 60)

    # 1. Health Check
    print("\n[1] Health Check...")
    client = RealtyPriceSeleniumClient(headless=True)
    health = await client.health_check()
    print(f"    결과: {'OK' if health else 'FAIL'}")

    # 2. Bot 직접 테스트 (래미안도곡카운티 - 실제 존재하는 단지)
    print("\n[2] Bot 직접 테스트 (래미안도곡카운티)...")
    bot = RealtyPriceSeleniumBot(headless=True)
    results = bot.search(
        sido="서울특별시",
        sigungu="강남구",
        road_address="서울특별시 강남구 도곡로 113",
        building_name="래미안도곡카운티",
        dong=None,
        ho=None,
    )

    if results:
        print(f"    조회 결과: {len(results)}건")
        for r in results[:5]:
            print(f"      - {r.dong}동 {r.ho}호: {r.price:,}원 ({r.exclusive_area}㎡)")
    else:
        print("    조회 결과 없음 (실패)")

    # 3. Client 테스트
    print("\n[3] Client fetch_price 테스트...")
    address = ResolvedAddress(
        road_address="서울특별시 강남구 도곡로 113",
        sido="서울특별시",
        sigungu="강남구",
        building_name="래미안도곡카운티",
    )
    query = EnrichedPriceQuery(
        address=address,
        housing_type=HousingType.APARTMENT,
        exclusive_area=84.0,
        dong="101",
        ho="101",
    )

    client = RealtyPriceSeleniumClient(headless=True)
    result = await client.fetch_price(query)

    if result:
        print(f"    공시가격: {result.price:,}원")
        print(f"    가격유형: {result.price_type}")
        print(f"    전용면적: {result.raw_data.get('exclusive_area')}㎡")
        print(f"    기준일: {result.raw_data.get('notice_date')}")
    else:
        print("    조회 실패")

    print("\n" + "=" * 60)
    print("테스트 완료")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(manual_test())
