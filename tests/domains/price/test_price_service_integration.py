"""price_service 통합 테스트.

실제 DB와 외부 API를 사용하여 시세 조회 로직을 검증한다.

E2E 방식:
1. JusoClient로 실제 주소 resolve
2. resolve된 주소로 service 호출

테스트 건물:
- 아파트: 쌍용자이 (충청남도 천안시 서북구 월봉1길 15)
- 오피스텔: 어진재 (서울특별시 동대문구 회기로 14)
- 연립다세대(연립): 기주빌라 (서울특별시 성북구 고려대로12길 65-4) 302호
- 연립다세대(다세대): 정현아트빌 (서울특별시 은평구 증산로19길 8-6) 402호
- 단독주택: 어반뷰타운하우스 (경기도 화성시 동탄구 금반1길 34)
- 다가구: 부산광역시 동래구 동래로53번길 35

실행 방법:
    uv run pytest tests/domains/price/test_price_service_integration.py -m integration -v -s

주의: 이 테스트는 외부 API를 호출하므로 네트워크가 필요하며,
실행 시간이 길 수 있다.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.price.address import ResolvedAddress
from app.domains.price.clients.juso_client import JusoClient
from app.domains.price.enums import HousingType, PriceSource
from app.domains.price.schemas import EnrichedPriceQuery
from app.domains.price.service import (
    get_price,
    get_waterfall_ranks,
    _get_cached_price,
    _fetch_from_api_waterfall,
)
from app.models.enums import PropertyTypeEnum
from app.models.price import TradePrice


# ────────────────────────────────────────────────────────────────
# API 키 로드
# ────────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def load_juso_api_keys() -> tuple[str, str]:
    """환경 변수 또는 .env 파일에서 Juso API 키 로드."""
    search_key = os.environ.get("JUSO_API_KEY", "")
    coord_key = os.environ.get("COORD_API_KEY", "")

    env_paths = [
        PROJECT_ROOT / ".env.local",
        PROJECT_ROOT
        / "app"
        / "domains"
        / "checklist"
        / "utils"
        / "price"
        / ".env.local",
    ]

    for env_path in env_paths:
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("JUSO_API_KEY=") and not search_key:
                    search_key = line.split("=", 1)[1].strip()
                if line.startswith("COORD_API_KEY=") and not coord_key:
                    coord_key = line.split("=", 1)[1].strip()

    if not search_key:
        pytest.skip("JUSO_API_KEY not found")

    return search_key, coord_key or search_key


# ────────────────────────────────────────────────────────────────
# 테스트 Fixtures
# ────────────────────────────────────────────────────────────────


@pytest.fixture
def juso_api_keys() -> tuple[str, str]:
    return load_juso_api_keys()


@pytest_asyncio.fixture
async def juso_client(juso_api_keys) -> JusoClient:
    """JusoClient 인스턴스."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        yield JusoClient(http, search_key, coord_key)


@pytest_asyncio.fixture
async def http_client() -> httpx.AsyncClient:
    """실제 HTTP 클라이언트."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        yield client


# ────────────────────────────────────────────────────────────────
# 주소 resolve fixtures (E2E 방식 - JusoClient 사용)
# ────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def apartment_address(juso_api_keys) -> ResolvedAddress:
    """아파트: 쌍용자이 (충청남도 천안시 서북구 월봉1길 15)."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        address = await juso.resolve(
            keyword="충청남도 천안시 서북구 월봉1길 15",
            include_coord=False,
        )
        print(f"\n[Fixture] 아파트 주소 resolve: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        return address


@pytest_asyncio.fixture
async def officetel_address(juso_api_keys) -> ResolvedAddress:
    """오피스텔: 어진재 (서울특별시 동대문구 회기로 14)."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        address = await juso.resolve(
            keyword="서울특별시 동대문구 회기로 14",
            include_coord=False,
        )
        print(f"\n[Fixture] 오피스텔 주소 resolve: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        return address


@pytest_asyncio.fixture
async def villa_address(juso_api_keys) -> ResolvedAddress:
    """연립다세대: 기주빌라 (서울특별시 성북구 고려대로12길 65-4)."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        address = await juso.resolve(
            keyword="서울특별시 성북구 고려대로12길 65-4",
            include_coord=True,  # SafeJeonse는 좌표 기반 조회 필요
        )
        print(f"\n[Fixture] 연립다세대 주소 resolve: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        print(f"  좌표: lat={address.lat}, lng={address.lng}")
        return address


@pytest_asyncio.fixture
async def detached_address(juso_api_keys) -> ResolvedAddress:
    """단독주택: 어반뷰타운하우스 (경기도 화성시 동탄구 금반1길 34)."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        address = await juso.resolve(
            keyword="경기도 화성시 동탄구 금반1길 34",
            include_coord=False,
        )
        print(f"\n[Fixture] 단독주택 주소 resolve: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        return address


@pytest_asyncio.fixture
async def dagagu_address(juso_api_keys) -> ResolvedAddress:
    """다가구주택 (부산광역시 동래구 동래로53번길 35)."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        address = await juso.resolve(
            keyword="부산광역시 동래구 동래로53번길 35",
            include_coord=False,
        )
        print(f"\n[Fixture] 다가구 주소 resolve: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        return address


@pytest_asyncio.fixture
async def dasedae_address(juso_api_keys) -> ResolvedAddress:
    """다세대: 정현아트빌 (서울특별시 은평구 증산로19길 8-6)."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        address = await juso.resolve(
            keyword="서울특별시 은평구 증산로19길 8-6",
            include_coord=True,  # SafeJeonse는 좌표 기반 조회 필요
        )
        print(f"\n[Fixture] 다세대 주소 resolve: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        print(f"  좌표: lat={address.lat}, lng={address.lng}")
        return address


# ────────────────────────────────────────────────────────────────
# 주택유형별 Query Fixture
# ────────────────────────────────────────────────────────────────


@pytest.fixture
def apartment_query(apartment_address) -> EnrichedPriceQuery:
    """아파트 쿼리: 쌍용자이 107동 802호, 전용 114㎡."""
    return EnrichedPriceQuery(
        address=apartment_address,
        housing_type=HousingType.APARTMENT,
        exclusive_area=114.0,
        dong="107",
        ho="802",
        floor=8,
        completion_date=None,
        deposit=500_000_000,
    )


@pytest.fixture
def officetel_query(officetel_address) -> EnrichedPriceQuery:
    """오피스텔 쿼리: 어진재 601호, 전용 16㎡."""
    return EnrichedPriceQuery(
        address=officetel_address,
        housing_type=HousingType.OFFICETEL,
        exclusive_area=16.0,
        dong=None,
        ho="601",
        floor=6,
        completion_date=None,
        deposit=100_000_000,
    )


@pytest.fixture
def villa_query(villa_address) -> EnrichedPriceQuery:
    """연립다세대 쿼리: 기주빌라 302호, 전용 55㎡."""
    return EnrichedPriceQuery(
        address=villa_address,
        housing_type=HousingType.VILLA,
        exclusive_area=55.0,
        dong=None,
        ho="302",
        floor=3,
        completion_date=None,
        deposit=200_000_000,
    )


@pytest.fixture
def detached_query(detached_address) -> EnrichedPriceQuery:
    """단독주택 쿼리: 어반뷰타운하우스 103동."""
    return EnrichedPriceQuery(
        address=detached_address,
        housing_type=HousingType.DETACHED,
        exclusive_area=120.0,
        dong="103",
        ho=None,
        floor=None,
        completion_date=None,
        deposit=300_000_000,
    )


@pytest.fixture
def dagagu_query(dagagu_address) -> EnrichedPriceQuery:
    """다가구주택 쿼리."""
    return EnrichedPriceQuery(
        address=dagagu_address,
        housing_type=HousingType.DAGAGU,
        exclusive_area=100.0,
        dong=None,
        ho=None,
        floor=None,
        completion_date=None,
        deposit=250_000_000,
    )


@pytest.fixture
def dasedae_query(dasedae_address) -> EnrichedPriceQuery:
    """다세대 쿼리: 정현아트빌 402호, 전용 65㎡."""
    return EnrichedPriceQuery(
        address=dasedae_address,
        housing_type=HousingType.VILLA,  # 다세대도 VILLA 타입
        exclusive_area=65.0,
        dong=None,
        ho="402",
        floor=4,
        completion_date=None,
        deposit=200_000_000,
    )


# ────────────────────────────────────────────────────────────────
# DB 정리 Fixture
# ────────────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def clean_apartment_trade_price(
    db_session: AsyncSession, apartment_address: ResolvedAddress
):
    """테스트 전후 아파트 주소의 TradePrice 데이터 정리."""
    await db_session.execute(
        delete(TradePrice).where(TradePrice.pnu_code == apartment_address.pnu_code)
    )
    await db_session.commit()

    yield

    await db_session.execute(
        delete(TradePrice).where(TradePrice.pnu_code == apartment_address.pnu_code)
    )
    await db_session.commit()


# ────────────────────────────────────────────────────────────────
# DB 캐시 테스트 (실제 DB 사용)
# ────────────────────────────────────────────────────────────────


@pytest.mark.integration
class TestGetCachedPriceIntegration:
    """실제 DB를 사용한 캐시 조회 테스트."""

    @pytest.mark.asyncio
    async def test_cache_hit_with_real_db(
        self,
        db_session: AsyncSession,
        apartment_query: EnrichedPriceQuery,
        clean_apartment_trade_price,
    ):
        """실제 DB에 데이터 삽입 후 캐시 적중 테스트."""
        # Given: DB에 최근 시세 데이터 삽입 (resolve된 주소 사용)
        addr = apartment_query.address
        trade_price = TradePrice(
            housing_type=PropertyTypeEnum.APARTMENT,
            sido=addr.sido,
            sigungu=addr.sigungu,
            bjdong=addr.bjdong,
            bonbun=addr.bonbun,
            bubun=addr.bubun or "0",
            road_address=addr.road_address,
            jibun_address=addr.jibun_address,
            pnu_code=addr.pnu_code,
            building_name=addr.building_name or "쌍용자이",
            exclusive_area=114.0,
            floor=8,
            ho="802",
            trade_price=450_000_000,
            trade_date=date.today(),
            trade_year=date.today().year,
            trade_month=date.today().month,
            data_source="rtech",
        )
        db_session.add(trade_price)
        await db_session.commit()

        # When: 캐시 조회
        result = await _get_cached_price(db_session, apartment_query)

        # Then: 캐시 적중
        assert result is not None
        assert result.cached is True
        assert result.source == "rtech"
        assert result.price == 450_000_000

    @pytest.mark.asyncio
    async def test_cache_miss_with_real_db(
        self,
        db_session: AsyncSession,
        apartment_query: EnrichedPriceQuery,
        clean_apartment_trade_price,
    ):
        """DB에 데이터 없으면 캐시 미스."""
        # When: 캐시 조회 (데이터 없음)
        result = await _get_cached_price(db_session, apartment_query)

        # Then: None 반환
        assert result is None

    @pytest.mark.asyncio
    async def test_cache_expired_with_real_db(
        self,
        db_session: AsyncSession,
        apartment_query: EnrichedPriceQuery,
        clean_apartment_trade_price,
    ):
        """7일 이상 된 데이터는 캐시 만료."""
        # Given: 8일 전 데이터 삽입 (resolve된 주소 사용)
        old_date = date.today() - timedelta(days=8)
        addr = apartment_query.address
        trade_price = TradePrice(
            housing_type=PropertyTypeEnum.APARTMENT,
            sido=addr.sido,
            sigungu=addr.sigungu,
            bjdong=addr.bjdong,
            bonbun=addr.bonbun,
            bubun=addr.bubun or "0",
            pnu_code=addr.pnu_code,
            building_name=addr.building_name or "쌍용자이",
            exclusive_area=114.0,
            trade_price=440_000_000,
            trade_date=old_date,
            trade_year=old_date.year,
            trade_month=old_date.month,
            data_source="rtech",
        )
        db_session.add(trade_price)
        await db_session.commit()

        # created_at을 8일 전으로 수정 (캐시 만료 테스트용)
        trade_price.created_at = datetime.now(timezone.utc) - timedelta(days=8)
        await db_session.commit()

        # When: 캐시 조회
        result = await _get_cached_price(db_session, apartment_query)

        # Then: 캐시 미스 (만료)
        assert result is None


# ────────────────────────────────────────────────────────────────
# 외부 API 테스트 (실제 API 호출)
# ────────────────────────────────────────────────────────────────


@pytest.mark.integration
class TestFetchFromApiWaterfallIntegration:
    """실제 외부 API를 사용한 Waterfall 조회 테스트.

    주의: 네트워크 필요, 실행 시간 길 수 있음.

    Rank 우선순위 (숫자가 낮을수록 우선):
    - Rank 1: 최우선 (RTECH/공시가격)
    - Rank 2~5: 대안 소스
    - Rank 6 (또는 마지막): Fallback (수동 확인 필요)
    """

    @pytest.mark.asyncio
    async def test_apartment_waterfall_real_api(
        self, http_client: httpx.AsyncClient, apartment_query: EnrichedPriceQuery
    ):
        """아파트 시세 Waterfall 조회 (실제 API) - 쌍용자이.

        Waterfall: RTECH(1) -> REALTYPRICE(2) -> SAFE_JEONSE(3) -> REAL_TRANSACTION(4) -> PRESALE(5) -> FALLBACK(6)
        """
        print(f"\n{'=' * 60}")
        print("[아파트 시세 조회] 쌍용자이아파트")
        print(f"{'=' * 60}")
        print(f"  주소: {apartment_query.address.road_address}")
        print(f"  건물명: {apartment_query.address.building_name}")
        print(f"  법정동코드: {apartment_query.address.bjdong_code}")
        print(f"  전용면적: {apartment_query.exclusive_area}m2")
        print(f"  층수: {apartment_query.floor}층")

        result = await _fetch_from_api_waterfall(http_client, apartment_query)

        print("\n  ──────────────────────────────────────")
        print("  [결과]")
        if result is not None:
            assert result.rank >= 1
            assert result.price >= 0
            assert result.source in [s.value for s in PriceSource]

            status = (
                "자동 조회 성공" if result.rank < 6 else "수동 확인 필요 (Fallback)"
            )
            print(f"  상태: {status}")
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  유형: {result.price_type}")
        else:
            print("  상태: 시세 조회 실패 (모든 소스 실패)")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_villa_waterfall_real_api(
        self, http_client: httpx.AsyncClient, villa_query: EnrichedPriceQuery
    ):
        """연립다세대 시세 Waterfall 조회 (실제 API) - 기주빌라.

        Waterfall: REALTYPRICE(1, x140%) -> SAFE_JEONSE(2) -> REAL_TRANSACTION(3) -> FALLBACK(4)
        """
        print(f"\n{'=' * 60}")
        print("[연립다세대 시세 조회] 기주빌라")
        print(f"{'=' * 60}")
        print(f"  주소: {villa_query.address.road_address}")
        print(f"  건물명: {villa_query.address.building_name}")
        print(f"  전용면적: {villa_query.exclusive_area}m2")

        result = await _fetch_from_api_waterfall(http_client, villa_query)

        print("\n  ──────────────────────────────────────")
        print("  [결과]")
        if result is not None:
            assert result.rank >= 1
            assert result.price >= 0

            status = (
                "자동 조회 성공" if result.rank < 4 else "수동 확인 필요 (Fallback)"
            )
            print(f"  상태: {status}")
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  유형: {result.price_type}")
        else:
            print("  상태: 시세 조회 실패")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_waterfall_rank_order(
        self, http_client: httpx.AsyncClient, apartment_query: EnrichedPriceQuery
    ):
        """Waterfall Rank 순서 검증.

        첫 번째 성공한 Rank가 최우선 Rank인지 확인.
        """
        result = await _fetch_from_api_waterfall(http_client, apartment_query)

        if result is not None:
            expected_ranks = get_waterfall_ranks(HousingType.APARTMENT)
            expected_rank_numbers = [
                r.rank for r in expected_ranks if not r.is_fallback
            ]

            # 반환된 rank가 정의된 순서 내에 있어야 함
            assert result.rank in expected_rank_numbers or result.rank == 6  # Fallback
            print(f"\n[Rank 순서 검증] 사용된 Rank: {result.rank} ({result.source})")


# ────────────────────────────────────────────────────────────────
# 전체 흐름 테스트 (DB + API)
# ────────────────────────────────────────────────────────────────


@pytest.mark.integration
class TestGetPriceIntegration:
    """실제 DB와 API를 사용한 전체 시세 조회 테스트.

    get_price() 함수의 전체 흐름을 테스트:
    1. DB 캐시 확인
    2. 캐시 미스시 Waterfall API 조회
    """

    @pytest.mark.asyncio
    async def test_full_flow_cache_miss_then_api(
        self,
        db_session: AsyncSession,
        http_client: httpx.AsyncClient,
        apartment_query: EnrichedPriceQuery,
        clean_apartment_trade_price,
    ):
        """캐시 미스 -> API 조회 전체 흐름."""
        print(f"\n{'=' * 60}")
        print("[전체 흐름 테스트] 캐시 미스 -> API 조회")
        print(f"{'=' * 60}")

        result = await get_price(db_session, http_client, apartment_query)

        print("  [결과]")
        if result is not None:
            assert result.cached is False
            assert result.rank >= 1
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  캐시: {'예' if result.cached else '아니오'}")
        else:
            print("  상태: 모든 소스 조회 실패")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_full_flow_cache_hit(
        self,
        db_session: AsyncSession,
        http_client: httpx.AsyncClient,
        apartment_query: EnrichedPriceQuery,
        clean_apartment_trade_price,
    ):
        """캐시 적중 흐름."""
        print(f"\n{'=' * 60}")
        print("[전체 흐름 테스트] 캐시 적중")
        print(f"{'=' * 60}")

        # Given: DB에 캐시 데이터 삽입
        addr = apartment_query.address
        trade_price = TradePrice(
            housing_type=PropertyTypeEnum.APARTMENT,
            sido=addr.sido,
            sigungu=addr.sigungu,
            bjdong=addr.bjdong,
            bonbun=addr.bonbun,
            bubun=addr.bubun or "0",
            pnu_code=addr.pnu_code,
            building_name=addr.building_name or "쌍용자이",
            exclusive_area=114.0,
            floor=8,
            ho="802",
            trade_price=450_000_000,
            trade_date=date.today(),
            trade_year=date.today().year,
            trade_month=date.today().month,
            data_source="rtech",
        )
        db_session.add(trade_price)
        await db_session.commit()

        result = await get_price(db_session, http_client, apartment_query)

        print("  [결과]")
        assert result is not None
        assert result.cached is True
        assert result.price == 450_000_000
        print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
        print(f"  출처: {result.source}")
        print("  캐시: 예 (DB에서 조회)")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_skip_cache_forces_api_call(
        self,
        db_session: AsyncSession,
        http_client: httpx.AsyncClient,
        apartment_query: EnrichedPriceQuery,
        clean_apartment_trade_price,
    ):
        """skip_cache=True면 캐시 무시하고 API 호출."""
        print(f"\n{'=' * 60}")
        print("[전체 흐름 테스트] skip_cache=True")
        print(f"{'=' * 60}")

        # Given: DB에 캐시 데이터 삽입
        addr = apartment_query.address
        trade_price = TradePrice(
            housing_type=PropertyTypeEnum.APARTMENT,
            sido=addr.sido,
            sigungu=addr.sigungu,
            bjdong=addr.bjdong,
            bonbun=addr.bonbun,
            bubun=addr.bubun or "0",
            pnu_code=addr.pnu_code,
            building_name=addr.building_name or "쌍용자이",
            exclusive_area=114.0,
            trade_price=450_000_000,
            trade_date=date.today(),
            trade_year=date.today().year,
            trade_month=date.today().month,
            data_source="rtech",
        )
        db_session.add(trade_price)
        await db_session.commit()

        result = await get_price(
            db_session, http_client, apartment_query, skip_cache=True
        )

        print("  [결과]")
        if result is not None:
            assert result.cached is False
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print("  캐시: 아니오 (skip_cache로 강제 API 조회)")
        print(f"{'=' * 60}")


# ────────────────────────────────────────────────────────────────
# 주택유형별 시세 조회 테스트
# ────────────────────────────────────────────────────────────────


@pytest.mark.integration
class TestHousingTypeVariations:
    """다양한 주택유형에 대한 시세 조회 테스트.

    각 주택유형별로 실제 건물 주소를 사용하여 테스트.

    Rank 우선순위 (숫자가 낮을수록 우선):
    - 아파트/오피스텔: RTECH(1) -> REALTYPRICE(2) -> SAFE_JEONSE(3) -> REAL_TRANSACTION(4) -> PRESALE(5) -> FALLBACK(6)
    - 연립다세대: REALTYPRICE(1) -> SAFE_JEONSE(2) -> REAL_TRANSACTION(3) -> FALLBACK(4)
    - 단독/다가구: REALTYPRICE(1) -> REAL_TRANSACTION(2) -> FALLBACK(3)
    """

    @pytest.mark.asyncio
    async def test_officetel_waterfall(
        self, http_client: httpx.AsyncClient, officetel_query: EnrichedPriceQuery
    ):
        """오피스텔 시세 조회 - 어진재.

        Waterfall: RTECH(1) -> HOMETAX(2) -> SAFE_JEONSE(3) -> REAL_TRANSACTION(4) -> PRESALE(5) -> FALLBACK(6)
        """
        print(f"\n{'=' * 60}")
        print("[오피스텔 시세 조회] 어진재")
        print(f"{'=' * 60}")
        print(f"  주소: {officetel_query.address.road_address}")
        print(f"  건물명: {officetel_query.address.building_name}")
        print(f"  전용면적: {officetel_query.exclusive_area}m2")

        result = await _fetch_from_api_waterfall(http_client, officetel_query)

        print("\n  ──────────────────────────────────────")
        print("  [결과]")
        if result is not None:
            assert result.rank in [1, 2, 3, 4, 5, 6]
            status = (
                "자동 조회 성공" if result.rank < 6 else "수동 확인 필요 (Fallback)"
            )
            print(f"  상태: {status}")
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  유형: {result.price_type}")
        else:
            print("  상태: 시세 조회 실패")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_villa_waterfall(
        self, http_client: httpx.AsyncClient, villa_query: EnrichedPriceQuery
    ):
        """연립다세대(연립) 시세 조회 - 기주빌라.

        Waterfall: REALTYPRICE(1, x140%) -> SAFE_JEONSE(2) -> REAL_TRANSACTION(3) -> FALLBACK(4)
        """
        print(f"\n{'=' * 60}")
        print("[연립다세대-연립 시세 조회] 기주빌라")
        print(f"{'=' * 60}")
        print(f"  주소: {villa_query.address.road_address}")
        print(f"  건물명: {villa_query.address.building_name}")
        print(f"  전용면적: {villa_query.exclusive_area}m2")

        result = await _fetch_from_api_waterfall(http_client, villa_query)

        print("\n  ──────────────────────────────────────")
        print("  [결과]")
        if result is not None:
            assert result.rank in [1, 2, 3, 4]
            status = (
                "자동 조회 성공" if result.rank < 4 else "수동 확인 필요 (Fallback)"
            )
            print(f"  상태: {status}")
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  유형: {result.price_type}")
        else:
            print("  상태: 시세 조회 실패")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_dasedae_waterfall(
        self, http_client: httpx.AsyncClient, dasedae_query: EnrichedPriceQuery
    ):
        """연립다세대(다세대) 시세 조회 - 정현아트빌.

        Waterfall: REALTYPRICE(1, x140%) -> SAFE_JEONSE(2) -> REAL_TRANSACTION(3) -> FALLBACK(4)
        """
        print(f"\n{'=' * 60}")
        print("[연립다세대-다세대 시세 조회] 정현아트빌")
        print(f"{'=' * 60}")
        print(f"  주소: {dasedae_query.address.road_address}")
        print(f"  건물명: {dasedae_query.address.building_name}")
        print(f"  전용면적: {dasedae_query.exclusive_area}m2")

        result = await _fetch_from_api_waterfall(http_client, dasedae_query)

        print("\n  ──────────────────────────────────────")
        print("  [결과]")
        if result is not None:
            assert result.rank in [1, 2, 3, 4]
            status = (
                "자동 조회 성공" if result.rank < 4 else "수동 확인 필요 (Fallback)"
            )
            print(f"  상태: {status}")
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  유형: {result.price_type}")
        else:
            print("  상태: 시세 조회 실패")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_detached_waterfall(
        self, http_client: httpx.AsyncClient, detached_query: EnrichedPriceQuery
    ):
        """단독주택 시세 조회 - 어반뷰타운하우스.

        Waterfall: REALTYPRICE(1, x140%) -> REAL_TRANSACTION(2) -> FALLBACK(3)
        """
        print(f"\n{'=' * 60}")
        print("[단독주택 시세 조회] 어반뷰타운하우스")
        print(f"{'=' * 60}")
        print(f"  주소: {detached_query.address.road_address}")
        print(f"  건물명: {detached_query.address.building_name}")
        print(f"  전용면적: {detached_query.exclusive_area}m2")

        result = await _fetch_from_api_waterfall(http_client, detached_query)

        print("\n  ──────────────────────────────────────")
        print("  [결과]")
        if result is not None:
            assert result.rank in [1, 2, 3]
            status = (
                "자동 조회 성공" if result.rank < 3 else "수동 확인 필요 (Fallback)"
            )
            print(f"  상태: {status}")
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  유형: {result.price_type}")
        else:
            print("  상태: 시세 조회 실패")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_dagagu_waterfall(
        self, http_client: httpx.AsyncClient, dagagu_query: EnrichedPriceQuery
    ):
        """다가구주택 시세 조회 - 부산 동래구.

        Waterfall: REALTYPRICE(1, x140%) -> REAL_TRANSACTION(2) -> FALLBACK(3)
        """
        print(f"\n{'=' * 60}")
        print("[다가구 시세 조회] 부산 동래구")
        print(f"{'=' * 60}")
        print(f"  주소: {dagagu_query.address.road_address}")
        print(f"  건물명: {dagagu_query.address.building_name}")
        print(f"  전용면적: {dagagu_query.exclusive_area}m2")

        result = await _fetch_from_api_waterfall(http_client, dagagu_query)

        print("\n  ──────────────────────────────────────")
        print("  [결과]")
        if result is not None:
            assert result.rank in [1, 2, 3]
            status = (
                "자동 조회 성공" if result.rank < 3 else "수동 확인 필요 (Fallback)"
            )
            print(f"  상태: {status}")
            print(f"  시세: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  출처: {result.source} (Rank {result.rank})")
            print(f"  유형: {result.price_type}")
        else:
            print("  상태: 시세 조회 실패")
        print(f"{'=' * 60}")


# ────────────────────────────────────────────────────────────────
# 최저층/일반층 분기 테스트
# ────────────────────────────────────────────────────────────────


@pytest.mark.integration
class TestFloorVariations:
    """층수에 따른 시세 분기 테스트 - 쌍용자이 아파트.

    아파트 RTECH 시세:
    - 최저층(1~2층): 하한가만 사용
    - 일반층(3층 이상): (하한가 + 상한가) / 2 산술평균 사용
    """

    @pytest.mark.asyncio
    async def test_lowest_floor_price(
        self, http_client: httpx.AsyncClient, apartment_address: ResolvedAddress
    ):
        """최저층(1~2층) 시세 조회 - 하한가 적용."""
        query = EnrichedPriceQuery(
            address=apartment_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=114.0,
            dong="107",
            ho="102",
            floor=2,  # 최저층
        )

        print(f"\n{'=' * 60}")
        print("[층수별 시세 - 최저층] 쌍용자이 2층")
        print(f"{'=' * 60}")

        result = await _fetch_from_api_waterfall(http_client, query)

        print("  [결과]")
        if result is not None and result.source == "rtech":
            print(
                f"  시세(하한가): {result.price:,}원 ({result.price / 100_000_000:.2f}억)"
            )
            print(f"  출처: {result.source} (Rank {result.rank})")
        elif result is not None:
            print(f"  시세: {result.price:,}원")
            print(f"  출처: {result.source} (Rank {result.rank})")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_normal_floor_price(
        self, http_client: httpx.AsyncClient, apartment_address: ResolvedAddress
    ):
        """일반층(3층 이상) 시세 조회 - 산술평균 적용."""
        query = EnrichedPriceQuery(
            address=apartment_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=114.0,
            dong="107",
            ho="1002",
            floor=10,  # 일반층
        )

        print(f"\n{'=' * 60}")
        print("[층수별 시세 - 일반층] 쌍용자이 10층")
        print(f"{'=' * 60}")

        result = await _fetch_from_api_waterfall(http_client, query)

        print("  [결과]")
        if result is not None and result.source == "rtech":
            print(
                f"  시세(산술평균): {result.price:,}원 ({result.price / 100_000_000:.2f}억)"
            )
            print(f"  출처: {result.source} (Rank {result.rank})")
        elif result is not None:
            print(f"  시세: {result.price:,}원")
            print(f"  출처: {result.source} (Rank {result.rank})")
        print(f"{'=' * 60}")

    @pytest.mark.asyncio
    async def test_floor_price_comparison(
        self, http_client: httpx.AsyncClient, apartment_address: ResolvedAddress
    ):
        """최저층 vs 일반층 가격 비교.

        이론적으로 일반층 산술평균 >= 최저층 하한가
        """
        lowest_query = EnrichedPriceQuery(
            address=apartment_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=114.0,
            dong="107",
            ho="102",
            floor=1,
        )

        normal_query = EnrichedPriceQuery(
            address=apartment_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=114.0,
            dong="107",
            ho="1002",
            floor=10,
        )

        print(f"\n{'=' * 60}")
        print("[층수별 가격 비교] 쌍용자이 1층 vs 10층")
        print(f"{'=' * 60}")

        lowest_result = await _fetch_from_api_waterfall(http_client, lowest_query)
        normal_result = await _fetch_from_api_waterfall(http_client, normal_query)

        print("  [결과]")
        if (
            lowest_result is not None
            and normal_result is not None
            and lowest_result.source == "rtech"
            and normal_result.source == "rtech"
        ):
            print(
                f"  최저층(1층) 하한가: {lowest_result.price:,}원 ({lowest_result.price / 100_000_000:.2f}억)"
            )
            print(
                f"  일반층(10층) 산술평균: {normal_result.price:,}원 ({normal_result.price / 100_000_000:.2f}억)"
            )
            diff = normal_result.price - lowest_result.price
            print(f"  차액: {diff:,}원 ({diff / 10_000:.0f}만원)")
            # 산술평균 >= 하한가 검증 (동일 소스에서만)
            assert normal_result.price >= lowest_result.price
        else:
            print("  층수별 가격 비교 불가 (rtech 소스 조회 실패)")
        print(f"{'=' * 60}")
