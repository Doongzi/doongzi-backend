"""price_service 단위 테스트.

DB와 외부 API를 모킹하여 서비스 로직을 검증한다.
테스트 주소: 서울특별시 동대문구 회기로 14 어진재 601호

# uv run pytest tests/domains/price/test_price_service.py -v
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.domains.price.address import ResolvedAddress
from app.domains.price.enums import HousingType, PriceSource
from app.domains.price.schemas import (
    EnrichedPriceQuery,
    PriceResult,
    PriceServiceResult,
)
from app.domains.price.service import (
    get_price,
    get_rank_description,
    get_waterfall_ranks,
    _get_cached_price,
    _fetch_from_api_waterfall,
)


# ────────────────────────────────────────────────────────────────
# 테스트 Fixture
# ────────────────────────────────────────────────────────────────


@pytest.fixture
def hoegi_address() -> ResolvedAddress:
    """테스트용 주소: 서울특별시 동대문구 회기로 14 어진재 601호."""
    return ResolvedAddress(
        road_address="서울특별시 동대문구 회기로 14",
        jibun_address="서울특별시 동대문구 회기동 53-1",
        pnu_code="1123010100100530001",
        bjdong_code="1123010100",
        sigungu_code="11230",
        sido="서울특별시",
        sigungu="동대문구",
        bjdong="회기동",
        bonbun="53",
        bubun="1",
        building_name="어진재",
        dong=None,
        ho="601",
    )


@pytest.fixture
def hoegi_apartment_query(hoegi_address) -> EnrichedPriceQuery:
    """테스트용 아파트 쿼리 (어진재 601호, 전용 59㎡, 6층)."""
    return EnrichedPriceQuery(
        address=hoegi_address,
        housing_type=HousingType.APARTMENT,
        exclusive_area=59.0,
        dong=None,
        ho="601",
        floor=6,
        completion_date=None,
        deposit=300_000_000,
    )


@pytest.fixture
def hoegi_officetel_query(hoegi_address) -> EnrichedPriceQuery:
    """테스트용 오피스텔 쿼리."""
    return EnrichedPriceQuery(
        address=hoegi_address,
        housing_type=HousingType.OFFICETEL,
        exclusive_area=59.0,
        dong=None,
        ho="601",
        floor=6,
        completion_date=None,
        deposit=250_000_000,
    )


@pytest.fixture
def hoegi_villa_query(hoegi_address) -> EnrichedPriceQuery:
    """테스트용 연립다세대 쿼리."""
    return EnrichedPriceQuery(
        address=hoegi_address,
        housing_type=HousingType.VILLA,
        exclusive_area=59.0,
        dong=None,
        ho="601",
        floor=2,
        completion_date=None,
        deposit=200_000_000,
    )


@pytest.fixture
def hoegi_detached_query(hoegi_address) -> EnrichedPriceQuery:
    """테스트용 단독주택 쿼리."""
    return EnrichedPriceQuery(
        address=hoegi_address,
        housing_type=HousingType.DETACHED,
        exclusive_area=120.0,
        dong=None,
        ho=None,
        floor=None,
        completion_date=None,
        deposit=500_000_000,
    )


@pytest.fixture
def mock_http_client() -> httpx.AsyncClient:
    """Mock HTTP 클라이언트."""
    transport = httpx.MockTransport(lambda r: httpx.Response(200))
    return httpx.AsyncClient(transport=transport)


# ────────────────────────────────────────────────────────────────
# get_waterfall_ranks 테스트
# ────────────────────────────────────────────────────────────────


class TestGetWaterfallRanks:
    """주택유형별 Waterfall Rank 반환 테스트."""

    def test_apartment_ranks(self):
        """아파트: 6개 Rank (RTECH -> REALTYPRICE -> SAFE_JEONSE -> ...)."""
        ranks = get_waterfall_ranks(HousingType.APARTMENT)

        assert len(ranks) == 6
        assert ranks[0].source == PriceSource.RTECH
        assert ranks[0].rank == 1
        assert ranks[1].source == PriceSource.REALTYPRICE
        assert ranks[2].source == PriceSource.SAFE_JEONSE
        assert ranks[3].source == PriceSource.REAL_TRANSACTION
        assert ranks[4].source == PriceSource.PRESALE
        assert ranks[5].source == PriceSource.FALLBACK_MANUAL
        assert ranks[5].is_fallback is True

    def test_officetel_ranks(self):
        """오피스텔: HOMETAX 포함, 항상 하한가."""
        ranks = get_waterfall_ranks(HousingType.OFFICETEL)

        assert len(ranks) == 6
        assert ranks[0].source == PriceSource.RTECH
        assert ranks[0].use_lower_price_only is True  # 오피스텔은 항상 하한가
        assert ranks[1].source == PriceSource.HOMETAX  # 국세청 기준시가
        assert ranks[1].multiply_by_area is True  # ㎡당 가격

    def test_villa_ranks(self):
        """연립다세대: 4개 Rank (REALTYPRICE -> SAFE_JEONSE -> ...)."""
        ranks = get_waterfall_ranks(HousingType.VILLA)

        assert len(ranks) == 4
        assert ranks[0].source == PriceSource.REALTYPRICE
        assert ranks[0].price_multiplier == 1.4  # 공시가격 140%
        assert ranks[1].source == PriceSource.SAFE_JEONSE
        assert ranks[2].source == PriceSource.REAL_TRANSACTION
        assert ranks[3].source == PriceSource.FALLBACK_MANUAL

    def test_detached_ranks(self):
        """단독주택: 3개 Rank (REALTYPRICE -> REAL_TRANSACTION -> FALLBACK)."""
        ranks = get_waterfall_ranks(HousingType.DETACHED)

        assert len(ranks) == 3
        assert ranks[0].source == PriceSource.REALTYPRICE
        assert ranks[1].source == PriceSource.REAL_TRANSACTION
        assert ranks[2].source == PriceSource.FALLBACK_MANUAL

    def test_dagagu_ranks(self):
        """다가구: 단독주택과 동일한 Rank."""
        ranks = get_waterfall_ranks(HousingType.DAGAGU)

        assert len(ranks) == 3
        assert ranks[0].source == PriceSource.REALTYPRICE


# ────────────────────────────────────────────────────────────────
# _get_cached_price 테스트
# ────────────────────────────────────────────────────────────────


class TestGetCachedPrice:
    """DB 캐시 조회 테스트."""

    @pytest.mark.asyncio
    async def test_cache_hit(self, hoegi_apartment_query):
        """캐시 적중: 최근 7일 이내 데이터 반환."""
        mock_db = AsyncMock()

        # 캐시된 TradePrice Mock
        mock_trade_price = MagicMock()
        mock_trade_price.id = uuid.uuid4()
        mock_trade_price.data_source = "rtech"
        mock_trade_price.trade_price = 450_000_000
        mock_trade_price.trade_date = datetime.now(timezone.utc).date()
        mock_trade_price.exclusive_area = 59.0
        mock_trade_price.created_at = datetime.now(timezone.utc)

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_trade_price
        mock_db.execute.return_value = mock_result

        result = await _get_cached_price(mock_db, hoegi_apartment_query)

        assert result is not None
        assert result.cached is True
        assert result.source == "rtech"
        assert result.price == 450_000_000
        assert result.rank == 0  # 캐시는 rank 없음

    @pytest.mark.asyncio
    async def test_cache_miss(self, hoegi_apartment_query):
        """캐시 미스: None 반환."""
        mock_db = AsyncMock()

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_db.execute.return_value = mock_result

        result = await _get_cached_price(mock_db, hoegi_apartment_query)

        assert result is None

    @pytest.mark.asyncio
    async def test_cache_area_mismatch(self, hoegi_apartment_query):
        """면적 불일치 (3㎡ 초과): None 반환."""
        mock_db = AsyncMock()

        # 면적이 다른 캐시 데이터 (59㎡ vs 70㎡)
        mock_trade_price = MagicMock()
        mock_trade_price.exclusive_area = 70.0  # 11㎡ 차이
        mock_trade_price.created_at = datetime.now(timezone.utc)

        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_trade_price
        mock_db.execute.return_value = mock_result

        result = await _get_cached_price(mock_db, hoegi_apartment_query)

        assert result is None


# ────────────────────────────────────────────────────────────────
# _fetch_from_api_waterfall 테스트
# ────────────────────────────────────────────────────────────────


class TestFetchFromApiWaterfall:
    """Waterfall API 조회 테스트."""

    @pytest.mark.asyncio
    async def test_first_rank_success(self, hoegi_apartment_query, mock_http_client):
        """첫 번째 Rank에서 성공하면 바로 반환."""
        mock_price_result = PriceResult(
            source="rtech",
            price=450_000_000,
            price_type="부동산원시세",
            raw_data={"test": True},
        )

        with (
            patch("app.domains.price.service._create_client") as mock_create_client,
            patch(
                "app.domains.price.service._fetch_with_price_type",
                return_value=mock_price_result,
            ),
        ):
            mock_client = MagicMock()
            mock_create_client.return_value = mock_client

            result = await _fetch_from_api_waterfall(
                mock_http_client, hoegi_apartment_query
            )

        assert result is not None
        assert result.rank == 1
        assert result.source == "rtech"
        assert result.price == 450_000_000
        assert result.cached is False

    @pytest.mark.asyncio
    async def test_fallback_to_second_rank(
        self, hoegi_apartment_query, mock_http_client
    ):
        """첫 번째 Rank 실패 시 두 번째 Rank로 Fallback."""
        call_count = 0

        async def mock_fetch_with_price_type(client, query, rank_config):
            nonlocal call_count
            call_count += 1
            if rank_config.rank == 1:
                return None  # 첫 번째 실패
            return PriceResult(
                source="realtyprice",
                price=400_000_000,
                price_type="공동주택공시가격",
                raw_data={},
            )

        with (
            patch("app.domains.price.service._create_client") as mock_create_client,
            patch(
                "app.domains.price.service._fetch_with_price_type",
                side_effect=mock_fetch_with_price_type,
            ),
        ):
            mock_client = MagicMock()
            mock_create_client.return_value = mock_client

            result = await _fetch_from_api_waterfall(
                mock_http_client, hoegi_apartment_query
            )

        assert result is not None
        assert result.rank == 2
        assert result.source == "realtyprice"
        # 공시가격 140% 적용
        assert result.price == int(400_000_000 * 1.4)

    @pytest.mark.asyncio
    async def test_all_ranks_fail_returns_fallback(
        self, hoegi_apartment_query, mock_http_client
    ):
        """모든 Rank 실패 시 Fallback 반환."""
        with (
            patch("app.domains.price.service._create_client", return_value=None),
            patch("app.domains.price.service._create_fallback_result") as mock_fallback,
        ):
            mock_fallback.return_value = PriceServiceResult(
                source="fallback_manual",
                price=0,
                price_type="토지공시지가+건물시가표준액(140%)",
                rank=6,
                raw_data={"reason": "auto_price_unavailable"},
                requires_manual_input=True,
            )

            result = await _fetch_from_api_waterfall(
                mock_http_client, hoegi_apartment_query
            )

        assert result is not None
        assert result.rank == 6
        assert result.requires_manual_input is True

    @pytest.mark.asyncio
    async def test_presale_skip_when_completion_over_one_year(
        self, hoegi_apartment_query, mock_http_client
    ):
        """준공 1년 경과 시 분양가 Rank 건너뜀."""
        # 2년 전 준공
        hoegi_apartment_query.completion_date = datetime.now(timezone.utc) - timedelta(
            days=730
        )

        ranks_checked = []

        async def mock_fetch_with_price_type(client, query, rank_config):
            ranks_checked.append(rank_config.rank)
            return None

        with (
            patch("app.domains.price.service._create_client") as mock_create_client,
            patch(
                "app.domains.price.service._fetch_with_price_type",
                side_effect=mock_fetch_with_price_type,
            ),
            patch("app.domains.price.service._create_fallback_result") as mock_fallback,
        ):
            mock_client = MagicMock()
            mock_create_client.return_value = mock_client
            mock_fallback.return_value = PriceServiceResult(
                source="fallback_manual",
                price=0,
                price_type="fallback",
                rank=6,
                raw_data={},
            )

            await _fetch_from_api_waterfall(mock_http_client, hoegi_apartment_query)

        # Rank 5 (분양가)는 건너뛰어야 함
        assert 5 not in ranks_checked


# ────────────────────────────────────────────────────────────────
# RankConfig 설정값 테스트
# ────────────────────────────────────────────────────────────────


class TestRankConfig:
    """RankConfig 설정값 테스트.

    Note: 실제 _fetch_with_price_type 분기 로직은
    tests/clients/test_rtech_client_e2e.py에서 E2E 테스트로 검증.
    """

    def test_apartment_rtech_allows_average(self):
        """아파트 RTECH Rank는 use_lower_price_only=False (최저층 분기 허용)."""
        ranks = get_waterfall_ranks(HousingType.APARTMENT)
        rtech_rank = ranks[0]

        assert rtech_rank.source == PriceSource.RTECH
        assert rtech_rank.use_lower_price_only is False

    def test_officetel_rtech_uses_lower_only(self):
        """오피스텔 RTECH Rank는 use_lower_price_only=True (항상 하한가)."""
        ranks = get_waterfall_ranks(HousingType.OFFICETEL)
        rtech_rank = ranks[0]

        assert rtech_rank.source == PriceSource.RTECH
        assert rtech_rank.use_lower_price_only is True

    def test_officetel_hometax_multiply_by_area(self):
        """오피스텔 HOMETAX Rank는 multiply_by_area=True (㎡당 가격)."""
        ranks = get_waterfall_ranks(HousingType.OFFICETEL)
        hometax_rank = ranks[1]

        assert hometax_rank.source == PriceSource.HOMETAX
        assert hometax_rank.multiply_by_area is True
        assert hometax_rank.price_multiplier == 1.4

    def test_apartment_presale_requires_completion_check(self):
        """아파트 분양가 Rank는 requires_completion_check=True."""
        ranks = get_waterfall_ranks(HousingType.APARTMENT)
        presale_rank = next(r for r in ranks if r.source == PriceSource.PRESALE)

        assert presale_rank.requires_completion_check is True
        assert presale_rank.price_multiplier == 0.9

    def test_villa_realtyprice_multiplier(self):
        """연립다세대 공시가격 Rank는 140% 배율 적용."""
        ranks = get_waterfall_ranks(HousingType.VILLA)
        realtyprice_rank = ranks[0]

        assert realtyprice_rank.source == PriceSource.REALTYPRICE
        assert realtyprice_rank.price_multiplier == 1.4

    def test_fallback_rank_is_last(self):
        """모든 주택유형에서 마지막 Rank는 Fallback."""
        for housing_type in HousingType:
            ranks = get_waterfall_ranks(housing_type)
            fallback_rank = ranks[-1]

            assert fallback_rank.source == PriceSource.FALLBACK_MANUAL
            assert fallback_rank.is_fallback is True


# ────────────────────────────────────────────────────────────────
# get_price 통합 테스트 (메인 함수)
# ────────────────────────────────────────────────────────────────


class TestGetPrice:
    """메인 시세 조회 함수 테스트."""

    @pytest.mark.asyncio
    async def test_returns_cached_price_when_available(
        self, hoegi_apartment_query, mock_http_client
    ):
        """캐시가 있으면 캐시 반환."""
        mock_db = AsyncMock()

        cached_result = PriceServiceResult(
            source="rtech",
            price=450_000_000,
            price_type="캐시",
            rank=0,
            raw_data={"cached_id": "test"},
            cached=True,
        )

        with patch(
            "app.domains.price.service._get_cached_price", return_value=cached_result
        ):
            result = await get_price(mock_db, mock_http_client, hoegi_apartment_query)

        assert result is not None
        assert result.cached is True
        assert result.price == 450_000_000

    @pytest.mark.asyncio
    async def test_fetches_from_api_when_cache_miss(
        self, hoegi_apartment_query, mock_http_client
    ):
        """캐시 미스 시 API 조회."""
        mock_db = AsyncMock()

        api_result = PriceServiceResult(
            source="rtech",
            price=460_000_000,
            price_type="부동산원시세",
            rank=1,
            raw_data={},
            cached=False,
        )

        with (
            patch("app.domains.price.service._get_cached_price", return_value=None),
            patch(
                "app.domains.price.service._fetch_from_api_waterfall",
                return_value=api_result,
            ),
        ):
            result = await get_price(mock_db, mock_http_client, hoegi_apartment_query)

        assert result is not None
        assert result.cached is False
        assert result.rank == 1

    @pytest.mark.asyncio
    async def test_skip_cache_flag(self, hoegi_apartment_query, mock_http_client):
        """skip_cache=True면 캐시 조회 건너뜀."""
        mock_db = AsyncMock()

        api_result = PriceServiceResult(
            source="rtech",
            price=460_000_000,
            price_type="부동산원시세",
            rank=1,
            raw_data={},
            cached=False,
        )

        with (
            patch("app.domains.price.service._get_cached_price") as mock_cache,
            patch(
                "app.domains.price.service._fetch_from_api_waterfall",
                return_value=api_result,
            ),
        ):
            result = await get_price(
                mock_db, mock_http_client, hoegi_apartment_query, skip_cache=True
            )

        # _get_cached_price가 호출되지 않아야 함
        mock_cache.assert_not_called()
        assert result is not None

    @pytest.mark.asyncio
    async def test_returns_none_when_all_fail(
        self, hoegi_apartment_query, mock_http_client
    ):
        """캐시 미스 + API 전부 실패 시 None 반환."""
        mock_db = AsyncMock()

        with (
            patch("app.domains.price.service._get_cached_price", return_value=None),
            patch(
                "app.domains.price.service._fetch_from_api_waterfall", return_value=None
            ),
        ):
            result = await get_price(mock_db, mock_http_client, hoegi_apartment_query)

        assert result is None


# ────────────────────────────────────────────────────────────────
# get_rank_description 테스트
# ────────────────────────────────────────────────────────────────


class TestGetRankDescription:
    """Rank 설명 반환 테스트."""

    def test_apartment_rank_1(self):
        desc = get_rank_description(1, HousingType.APARTMENT)
        assert desc == "부동산테크시세"

    def test_apartment_rank_2(self):
        desc = get_rank_description(2, HousingType.APARTMENT)
        assert desc == "공동주택공시가격140%"

    def test_officetel_rank_2(self):
        desc = get_rank_description(2, HousingType.OFFICETEL)
        assert desc == "국세청기준시가140%"

    def test_villa_rank_1(self):
        desc = get_rank_description(1, HousingType.VILLA)
        assert desc == "공동주택공시가격140%"

    def test_unknown_rank(self):
        desc = get_rank_description(99, HousingType.APARTMENT)
        assert desc == "알수없음"


# ────────────────────────────────────────────────────────────────
# EnrichedPriceQuery 헬퍼 메서드 테스트
# ────────────────────────────────────────────────────────────────


class TestEnrichedPriceQueryHelpers:
    """EnrichedPriceQuery 헬퍼 메서드 테스트."""

    def test_is_lowest_floor_true(self, hoegi_address):
        """1~2층은 최저층."""
        query = EnrichedPriceQuery(
            address=hoegi_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=59.0,
            floor=1,
        )
        assert query.is_lowest_floor() is True

        query.floor = 2
        assert query.is_lowest_floor() is True

    def test_is_lowest_floor_false(self, hoegi_address):
        """3층 이상은 최저층 아님."""
        query = EnrichedPriceQuery(
            address=hoegi_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=59.0,
            floor=3,
        )
        assert query.is_lowest_floor() is False

    def test_is_lowest_floor_none(self, hoegi_address):
        """층수 정보 없으면 False."""
        query = EnrichedPriceQuery(
            address=hoegi_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=59.0,
            floor=None,
        )
        assert query.is_lowest_floor() is False

    def test_is_within_one_year_of_completion_true(self, hoegi_address):
        """준공 후 1년 미경과."""
        query = EnrichedPriceQuery(
            address=hoegi_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=59.0,
            completion_date=datetime.now(timezone.utc) - timedelta(days=100),
        )
        assert query.is_within_one_year_of_completion() is True

    def test_is_within_one_year_of_completion_false(self, hoegi_address):
        """준공 후 1년 경과."""
        query = EnrichedPriceQuery(
            address=hoegi_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=59.0,
            completion_date=datetime.now(timezone.utc) - timedelta(days=400),
        )
        assert query.is_within_one_year_of_completion() is False

    def test_is_within_one_year_of_completion_none(self, hoegi_address):
        """준공일 정보 없으면 False."""
        query = EnrichedPriceQuery(
            address=hoegi_address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=59.0,
            completion_date=None,
        )
        assert query.is_within_one_year_of_completion() is False
