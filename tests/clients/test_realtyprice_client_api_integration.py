"""RealtyPriceClient API 통합 테스트.

실제 realtyprice.kr JSON API에 접속하여 공시가격을 조회한다.

실행 방법:
    uv run pytest tests/clients/test_realtyprice_client_api_integration.py -v -m integration

환경 요구사항:
    - 인터넷 연결
"""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from tests.clients.conftest import (
    EnrichedPriceQuery,
    HousingType,
    ResolvedAddress,
)
from app.domains.checklist.utils.price.clients.realtyprice_client_api import (
    RealtyPriceClient,
)


pytestmark = [
    pytest.mark.integration,
]


# ────────────────────────────────────────────
# Test Fixtures
# ────────────────────────────────────────────


@pytest.fixture
def http_client() -> httpx.AsyncClient:
    """실제 HTTP 요청용 AsyncClient."""
    return httpx.AsyncClient(timeout=30.0)


@pytest.fixture
def detached_house_address() -> ResolvedAddress:
    """단독주택 주소 (실제 존재하는 주소).

    서울시 강남구 역삼동 단독주택 예시.
    """
    return ResolvedAddress(
        road_address="서울특별시 강남구 역삼로 123",
        jibun_address="서울특별시 강남구 역삼동 718-2",
        pnu_code="1168010100007180002",  # 강남구 역삼동 718-2
        bjdong_code="1168010100",
        sigungu_code="11680",
        sido="서울특별시",
        sigungu="강남구",
        bjdong="역삼동",
        bonbun="718",
        bubun="2",
    )


@pytest.fixture
def detached_query(detached_house_address) -> EnrichedPriceQuery:
    """단독주택 조회 쿼리."""
    return EnrichedPriceQuery(
        address=detached_house_address,
        housing_type=HousingType.DETACHED,
        exclusive_area=150.0,
    )


@pytest.fixture
def land_address() -> ResolvedAddress:
    """토지 주소 (개별공시지가 조회용).

    서울시 서초구 서초동 토지 예시.
    """
    return ResolvedAddress(
        road_address="서울특별시 서초구 서초대로 123",
        jibun_address="서울특별시 서초구 서초동 1328-3",
        pnu_code="1165010200013280003",  # 서초구 서초동 1328-3
        bjdong_code="1165010200",
        sigungu_code="11650",
        sido="서울특별시",
        sigungu="서초구",
        bjdong="서초동",
        bonbun="1328",
        bubun="3",
    )


@pytest.fixture
def land_query(land_address) -> EnrichedPriceQuery:
    """토지 조회 쿼리 (개별공시지가)."""
    return EnrichedPriceQuery(
        address=land_address,
        housing_type=HousingType.DETACHED,
        exclusive_area=100.0,
    )


# ────────────────────────────────────────────
# Health Check Tests
# ────────────────────────────────────────────


class TestHealthCheck:
    """API 가용성 테스트."""

    @pytest.mark.asyncio
    async def test_health_check_success(self, http_client):
        """realtyprice.kr API 접근 가능 여부 확인."""
        client = RealtyPriceClient(http_client)
        result = await client.health_check()

        assert result is True


# ────────────────────────────────────────────
# Individual House Price Tests (개별단독주택)
# ────────────────────────────────────────────


class TestIndividualHousePrice:
    """개별단독주택 공시가격 조회 테스트."""

    @pytest.mark.asyncio
    async def test_fetch_individual_house_price(self, http_client, detached_query):
        """개별단독주택 공시가격 조회 - 실제 API 호출."""
        client = RealtyPriceClient(http_client)
        result = await client._fetch_individual_house_price(detached_query)

        # 결과가 있을 수도 없을 수도 있음 (실제 데이터 의존)
        if result is not None:
            assert result.price > 0
            assert result.price_type == "개별단독주택공시가격"
            assert result.source == "realtyprice"
            print(f"\n개별단독주택 공시가격: {result.price:,}원")
        else:
            print("\n개별단독주택 공시가격: 조회 결과 없음 (해당 주소 데이터 없음)")


# ────────────────────────────────────────────
# Land Price Tests (개별공시지가)
# ────────────────────────────────────────────


class TestLandPrice:
    """개별공시지가 조회 테스트."""

    @pytest.mark.asyncio
    async def test_fetch_land_price(self, http_client, land_query):
        """개별공시지가 조회 - 실제 API 호출."""
        client = RealtyPriceClient(http_client)
        result = await client.fetch_land_price(land_query)

        # 결과가 있을 수도 없을 수도 있음 (실제 데이터 의존)
        if result is not None:
            assert result.price > 0
            assert result.price_type == "개별공시지가"
            assert result.source == "realtyprice"
            assert result.raw_data.get("unit") == "원/㎡"
            print(f"\n개별공시지가: {result.price:,}원/㎡")
        else:
            print("\n개별공시지가: 조회 결과 없음 (해당 주소 데이터 없음)")


# ────────────────────────────────────────────
# PNU Parsing Tests
# ────────────────────────────────────────────


class TestPnuParsing:
    """PNU 코드 파싱 검증 (실제 API 파라미터로 사용)."""

    def test_parse_pnu_gangnam(self):
        """강남구 역삼동 PNU 파싱."""
        pnu = "1168010100007180002"
        result = RealtyPriceClient._parse_pnu(pnu)

        assert result["reg"] == "11680"  # 강남구
        assert result["eub"] == "10100"  # 역삼동
        assert result["san"] == "0"      # 산 아님
        assert result["bun1"] == "0718"  # 본번
        assert result["bun2"] == "0002"  # 부번

    def test_parse_pnu_seocho(self):
        """서초구 서초동 PNU 파싱."""
        pnu = "1165010200013280003"
        result = RealtyPriceClient._parse_pnu(pnu)

        assert result["reg"] == "11650"  # 서초구
        assert result["eub"] == "10200"  # 서초동
        assert result["san"] == "0"      # 산 아님
        assert result["bun1"] == "1328"  # 본번
        assert result["bun2"] == "0003"  # 부번


# ────────────────────────────────────────────
# Manual Test Runner
# ────────────────────────────────────────────


async def manual_test():
    """수동 테스트 실행."""
    logging.basicConfig(level=logging.INFO)

    print("=" * 60)
    print("RealtyPrice API 통합 테스트")
    print("=" * 60)

    async with httpx.AsyncClient(timeout=30.0) as http_client:
        client = RealtyPriceClient(http_client)

        # 1. Health Check
        print("\n[1] Health Check...")
        health = await client.health_check()
        print(f"    결과: {'OK' if health else 'FAIL'}")

        # 2. 개별단독주택 조회
        print("\n[2] 개별단독주택 공시가격 조회...")
        address = ResolvedAddress(
            pnu_code="1168010100007180002",
            sido="서울특별시",
            sigungu="강남구",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.DETACHED,
            exclusive_area=150.0,
        )
        result = await client._fetch_individual_house_price(query)
        if result:
            print(f"    공시가격: {result.price:,}원")
        else:
            print("    조회 결과 없음")

        # 3. 개별공시지가 조회
        print("\n[3] 개별공시지가 조회...")
        land_address = ResolvedAddress(
            pnu_code="1165010200013280003",
            sido="서울특별시",
            sigungu="서초구",
        )
        land_query = EnrichedPriceQuery(
            address=land_address,
            housing_type=HousingType.DETACHED,
            exclusive_area=100.0,
        )
        result = await client.fetch_land_price(land_query)
        if result:
            print(f"    공시지가: {result.price:,}원/㎡")
        else:
            print("    조회 결과 없음")

    print("\n" + "=" * 60)
    print("테스트 완료")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(manual_test())
