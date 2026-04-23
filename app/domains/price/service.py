"""시세 조회 서비스.

DB 캐시 확인 → 외부 API 조회 (Waterfall) → DB 저장을 조율한다.

주택가 산정 로직 (HUG 가이드라인):
- 그룹 A (아파트/오피스텔):
  Rank 1: KB시세/부동산테크(R-Tech) 시세
  Rank 2: 공시가격 (아파트: 공동주택, 오피스텔: 국세청 기준시가 × 140%)
  Rank 3: 안심전세 참고시세 하한가
  Rank 4: 1년 이내 매매 실거래가
  Rank 5: 분양가격의 90% (준공 1년 미경과)
  Rank 6: 토지공시지가 + 건물시가표준액 (140%)

- 그룹 B (연립다세대):
  Rank 1: 공동주택가격의 140%
  Rank 2: 안심전세 참고시세 하한가
  Rank 3: 1년 이내 매매 실거래가
  Rank 4: 토지공시지가 + 건물시가표준액 (140%)

- 그룹 B (단독/다가구):
  Rank 1: 개별단독주택가격의 140%
  Rank 2: 1년 이내 매매 실거래가
  Rank 3: 토지공시지가 + 건물시가표준액 (140%)

  # TODO 1년 이내 매매 실거래가가 등기부등본 내 매매 내역과 같다는 전제하에, API 연동했는데, 추후 등기부등본 OCR 고도화해서, 매매 내역이 일치하는지 검증하는 로직을 추가해볼 수도 있을 것 같음.(매매 내역이 일치하지 않으면 실거래가 Rank는 건너뛰고 다음 Rank로 넘어감)

  # TODO 실제 fallback 로직에서는 유선 확인이 필요하므로 0원을 반환하고 수동 입력이 필요함을 표시한다.
# 건물 시가표준액 확인법 : 유선으로 관할지자체(구청 등) 해당과(세무과 등)에 확인 또는 임대인으로부터 취득세납부확인서 징구

"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domains.price.clients import ClientFactory
from app.domains.price.clients.base_client import BaseClient
from app.domains.price.enums import HousingType, PriceSource
from app.domains.price.schemas import (
    EnrichedPriceQuery,
    PriceResult,
    PriceServiceResult,
)
from app.models.price import TradePrice

if TYPE_CHECKING:
    pass

settings = get_settings()

logger = logging.getLogger("price.service")

# ────────────────────────────────────────────────────────────────
# 설정 상수
# ────────────────────────────────────────────────────────────────

CACHE_VALID_DAYS: int = 7
"""DB 캐시 유효 기간 (일). 최근 N일 이내 조회 결과를 캐시로 사용한다."""

# 공시가격 배율 상수
OFFICIAL_PRICE_MULTIPLIER: float = 1.4
"""그룹 B 공시가격 배율. 연립/다세대/단독/다가구는 공시가격 × 140%를 적용한다."""

HOMETAX_PRICE_MULTIPLIER: float = 1.4
"""오피스텔 국세청 기준시가 배율. 기준시가 × 140%를 적용한다."""

PRESALE_PRICE_MULTIPLIER: float = 0.9
"""분양가격 배율. 준공 1년 미경과 시 분양가 × 90%를 적용한다."""


# ────────────────────────────────────────────────────────────────
# Waterfall Rank 정의 (주택유형별 우선순위)
# ────────────────────────────────────────────────────────────────


@dataclass
class RankConfig:
    """Waterfall Rank 설정."""

    rank: int
    source: PriceSource
    price_multiplier: float = 1.0
    description: str = ""
    multiply_by_area: bool = False
    """True면 조회된 가격에 전용면적(㎡)을 곱한다. 국세청 기준시가(㎡당 가격)용."""

    requires_completion_check: bool = False
    """True면 준공 1년 미경과 조건을 검증한다. 분양가용."""

    is_fallback: bool = False
    """True면 Fallback Rank로, 수동 입력이 필요함을 표시한다."""

    use_lower_price_only: bool = False
    """True면 하한가만 사용. False면 최저층 여부에 따라 하한가/산술평균 분기."""


def _get_waterfall_ranks_group_a_apartment() -> list[RankConfig]:
    """그룹 A (아파트) Waterfall Rank.

    최저층(1~2층): 하한가 적용
    그 외: 상한가/하한가 산술평균 적용
    """
    return [
        RankConfig(
            rank=1,
            source=PriceSource.RTECH,
            price_multiplier=1.0,
            description="부동산테크시세",
            use_lower_price_only=False,  # 최저층 여부에 따라 분기
        ),
        RankConfig(
            rank=2,
            source=PriceSource.REALTYPRICE,
            price_multiplier=OFFICIAL_PRICE_MULTIPLIER,
            description="공동주택공시가격140%",
        ),
        RankConfig(
            rank=3,
            source=PriceSource.SAFE_JEONSE,
            price_multiplier=1.0,
            description="안심전세참고시세",
        ),
        RankConfig(
            rank=4,
            source=PriceSource.REAL_TRANSACTION,
            price_multiplier=1.0,
            description="실거래가",
        ),
        RankConfig(
            rank=5,
            source=PriceSource.PRESALE,
            price_multiplier=PRESALE_PRICE_MULTIPLIER,
            description="분양가격90%",
            requires_completion_check=True,  # 준공 1년 미경과 검증
        ),
        RankConfig(
            rank=6,
            source=PriceSource.FALLBACK_MANUAL,
            price_multiplier=OFFICIAL_PRICE_MULTIPLIER,
            description="토지공시지가+건물시가표준액(140%)",
            is_fallback=True,
        ),
    ]


def _get_waterfall_ranks_group_a_officetel() -> list[RankConfig]:
    """그룹 A (오피스텔) Waterfall Rank.

    오피스텔은 공동주택 공시가격이 없으므로 국세청 기준시가 × 140%를 사용한다.
    국세청 기준시가는 ㎡당 가격이므로 전용면적을 곱해야 한다.
    오피스텔은 항상 하한가 적용.
    """
    return [
        RankConfig(
            rank=1,
            source=PriceSource.RTECH,
            price_multiplier=1.0,
            description="부동산테크시세",
            use_lower_price_only=True,  # 오피스텔은 항상 하한가
        ),
        RankConfig(
            rank=2,
            source=PriceSource.HOMETAX,
            price_multiplier=HOMETAX_PRICE_MULTIPLIER,
            description="국세청기준시가140%",
            multiply_by_area=True,
        ),
        RankConfig(
            rank=3,
            source=PriceSource.SAFE_JEONSE,
            price_multiplier=1.0,
            description="안심전세참고시세",
        ),
        RankConfig(
            rank=4,
            source=PriceSource.REAL_TRANSACTION,
            price_multiplier=1.0,
            description="실거래가",
        ),
        RankConfig(
            rank=5,
            source=PriceSource.PRESALE,
            price_multiplier=PRESALE_PRICE_MULTIPLIER,
            description="분양가격90%",
            requires_completion_check=True,
        ),
        RankConfig(
            rank=6,
            source=PriceSource.FALLBACK_MANUAL,
            price_multiplier=OFFICIAL_PRICE_MULTIPLIER,
            description="토지공시지가+건물시가표준액(140%)",
            is_fallback=True,
        ),
    ]


def _get_waterfall_ranks_group_b_villa() -> list[RankConfig]:
    """그룹 B (연립다세대) Waterfall Rank."""
    return [
        RankConfig(
            rank=1,
            source=PriceSource.REALTYPRICE,
            price_multiplier=OFFICIAL_PRICE_MULTIPLIER,
            description="공동주택공시가격140%",
        ),
        RankConfig(
            rank=2,
            source=PriceSource.SAFE_JEONSE,
            price_multiplier=1.0,
            description="안심전세참고시세",
        ),
        RankConfig(
            rank=3,
            source=PriceSource.REAL_TRANSACTION,
            price_multiplier=1.0,
            description="실거래가",
        ),
        RankConfig(
            rank=4,
            source=PriceSource.FALLBACK_MANUAL,
            price_multiplier=OFFICIAL_PRICE_MULTIPLIER,
            description="토지공시지가+건물시가표준액(140%)",
            is_fallback=True,
        ),
    ]


def _get_waterfall_ranks_group_b_detached() -> list[RankConfig]:
    """그룹 B (단독/다가구) Waterfall Rank."""
    return [
        RankConfig(
            rank=1,
            source=PriceSource.REALTYPRICE,
            price_multiplier=OFFICIAL_PRICE_MULTIPLIER,
            description="개별단독주택공시가격140%",
        ),
        RankConfig(
            rank=2,
            source=PriceSource.REAL_TRANSACTION,
            price_multiplier=1.0,
            description="실거래가",
        ),
        RankConfig(
            rank=3,
            source=PriceSource.FALLBACK_MANUAL,
            price_multiplier=OFFICIAL_PRICE_MULTIPLIER,
            description="토지공시지가+건물시가표준액(140%)",
            is_fallback=True,
        ),
    ]


def get_waterfall_ranks(housing_type: HousingType) -> list[RankConfig]:
    """주택유형에 따른 Waterfall Rank 목록을 반환한다.

    Args:
        housing_type: HUG 가이드라인 기준 주택유형

    Returns:
        RankConfig 목록 (우선순위 순)
    """
    if housing_type == HousingType.OFFICETEL:
        return _get_waterfall_ranks_group_a_officetel()

    if housing_type.is_group_a():
        return _get_waterfall_ranks_group_a_apartment()

    if housing_type.is_villa:
        return _get_waterfall_ranks_group_b_villa()

    if housing_type.is_detached_like:
        return _get_waterfall_ranks_group_b_detached()

    # 기타 유형은 연립다세대 로직 적용
    logger.warning("[PRICE] 미정의 주택유형, 연립다세대 Rank 적용: %s", housing_type)
    return _get_waterfall_ranks_group_b_villa()


# ────────────────────────────────────────────────────────────────
# 메인 서비스 함수
# ────────────────────────────────────────────────────────────────


async def get_price(
    db: AsyncSession,
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
    *,
    skip_cache: bool = False,
) -> PriceServiceResult | None:
    """시세를 조회하여 반환한다.

    Waterfall 로직:
    1. DB 캐시 확인 (최근 N일 이내)
    2. 캐시 없으면 → 주택유형별 우선순위에 따라 API 순차 호출
    3. 성공한 첫 번째 결과 반환

    Args:
        db: DB 세션
        http_client: HTTP 클라이언트
        query: 시세 조회 쿼리 (주소, 주택유형, 전용면적 등)
        skip_cache: True면 DB 캐시를 무시하고 API 조회

    Returns:
        PriceServiceResult 또는 None (모든 소스 조회 실패 시)
    """
    # 1. DB 캐시 확인
    if not skip_cache:
        cached = await _get_cached_price(db, query)
        if cached:
            logger.info(
                "[PRICE] 캐시 적중: address=%s, source=%s, price=%s",
                query.address.road_address,
                cached.source,
                cached.price,
            )
            return cached

    # 2. Waterfall 로직으로 API 순차 호출
    result = await _fetch_from_api_waterfall(http_client, query)
    if result is None:
        logger.warning(
            "[PRICE] 모든 소스 조회 실패: address=%s, housing_type=%s",
            query.address.road_address,
            query.housing_type.value,
        )
        return None

    logger.info(
        "[PRICE] 조회 성공: address=%s, source=%s, rank=%d, price=%s",
        query.address.road_address,
        result.source,
        result.rank,
        result.price,
    )

    return result


async def _get_cached_price(
    db: AsyncSession,
    query: EnrichedPriceQuery,
) -> PriceServiceResult | None:
    """DB에서 최근 시세 캐시를 조회한다.

    Args:
        db: DB 세션
        query: 시세 조회 쿼리

    Returns:
        PriceServiceResult (cached=True) 또는 None
    """
    threshold = datetime.now(timezone.utc) - timedelta(days=CACHE_VALID_DAYS)

    # PNU 코드로 조회
    stmt = (
        select(TradePrice)
        .where(
            TradePrice.pnu_code == query.address.pnu_code,
            TradePrice.created_at >= threshold,
        )
        .order_by(TradePrice.created_at.desc())
        .limit(1)
    )

    result = await db.execute(stmt)
    trade_price = result.scalar_one_or_none()

    if trade_price is None:
        return None

    # 안전장치 - 전용면적 매칭 (허용 오차 3㎡)
    if trade_price.exclusive_area is not None:
        area_diff = abs((trade_price.exclusive_area or 0) - query.exclusive_area)
        if area_diff > 3.0:
            logger.debug(
                "[PRICE] 캐시 면적 불일치: cached=%.1f, query=%.1f",
                trade_price.exclusive_area,
                query.exclusive_area,
            )
            return None

    return PriceServiceResult(
        source=trade_price.data_source,
        price=trade_price.trade_price,
        price_type="캐시",
        rank=0,  # 캐시는 rank 없음
        raw_data={
            "cached_id": str(trade_price.id),
            "trade_date": str(trade_price.trade_date),
        },
        cached=True,
        retrieved_at=trade_price.created_at,
    )


async def _fetch_from_api_waterfall(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> PriceServiceResult | None:
    """외부 API에서 시세를 조회한다 (Waterfall 방식).

    주택유형별 우선순위에 따라 클라이언트를 순차 호출하고,
    첫 번째 성공한 결과를 반환한다.

    Args:
        http_client: HTTP 클라이언트
        query: 시세 조회 쿼리

    Returns:
        PriceServiceResult 또는 None (모든 소스 실패 시)
    """
    ranks = get_waterfall_ranks(query.housing_type)

    for rank_config in ranks:
        # 준공 1년 미경과 검증 (분양가용)
        if rank_config.requires_completion_check:
            if not query.is_within_one_year_of_completion():
                logger.debug(
                    "[PRICE] Rank %d 건너뜀: 준공 1년 경과 또는 준공일 정보 없음",
                    rank_config.rank,
                )
                continue

        # Fallback Rank 처리 (토지+건물 시가표준액)
        if rank_config.is_fallback:
            return await _create_fallback_result(rank_config, query, http_client)

        # 클라이언트 인스턴스 생성
        client = _create_client(rank_config.source, http_client, query.housing_type)
        if client is None:
            logger.debug(
                "[PRICE] Rank %d 클라이언트 미등록: source=%s",
                rank_config.rank,
                rank_config.source.value,
            )
            continue

        # 시세 조회
        logger.debug(
            "[PRICE] Rank %d 시도: source=%s, address=%s",
            rank_config.rank,
            rank_config.source.value,
            query.address.road_address,
        )

        # R-Tech의 경우 최저층/산술평균 분기 처리
        result = await _fetch_with_price_type(client, query, rank_config)

        if result is None:
            logger.debug(
                "[PRICE] Rank %d 실패: source=%s",
                rank_config.rank,
                rank_config.source.value,
            )
            continue

        # 가격 계산
        base_price = result.price

        # multiply_by_area: ㎡당 가격인 경우 전용면적을 곱함 (국세청 기준시가 등)
        if rank_config.multiply_by_area:
            base_price = int(base_price * query.exclusive_area)
            logger.debug(
                "[PRICE] 면적 적용: %d원/㎡ × %.2f㎡ = %d원",
                result.price,
                query.exclusive_area,
                base_price,
            )

        # 배율 적용 (공시가격 140%, 분양가 90% 등)
        final_price = int(base_price * rank_config.price_multiplier)

        logger.info(
            "[PRICE] Rank %d 성공: source=%s, raw_price=%d, multiplier=%.2f, final_price=%d",
            rank_config.rank,
            rank_config.source.value,
            result.price,
            rank_config.price_multiplier,
            final_price,
        )

        return PriceServiceResult(
            source=result.source,
            price=final_price,
            price_type=rank_config.description or result.price_type,
            rank=rank_config.rank,
            raw_data=result.raw_data,
            cached=False,
            retrieved_at=result.retrieved_at,
        )

    return None


async def _fetch_with_price_type(
    client: BaseClient,
    query: EnrichedPriceQuery,
    rank_config: RankConfig,
) -> PriceResult | None:
    """클라이언트로 시세를 조회하되, 최저층/산술평균 분기를 처리한다.

    Args:
        client: 시세 조회 클라이언트
        query: 시세 조회 쿼리
        rank_config: Rank 설정

    Returns:
        PriceResult 또는 None
    """
    from app.domains.price.clients.rtech_client import RtechClient

    # R-Tech 클라이언트의 경우 최저층/산술평균 분기
    if isinstance(client, RtechClient):
        # 오피스텔이거나 use_lower_price_only=True면 항상 하한가
        if rank_config.use_lower_price_only:
            return await client.fetch_price(query)

        # 최저층(1~2층)이면 하한가, 그 외는 산술평균
        if query.is_lowest_floor():
            logger.debug("[PRICE] 최저층(%d층) → 하한가 적용", query.floor)
            return await client.fetch_price(query)
        else:
            logger.debug("[PRICE] 일반층(%s) → 산술평균 적용", query.floor)
            return await client.fetch_price_average(query)

    # 그 외 클라이언트는 기본 fetch
    return await client.fetch_price(query)


async def _create_fallback_result(
    rank_config: RankConfig,
    query: EnrichedPriceQuery,
    http_client: httpx.AsyncClient,
) -> PriceServiceResult:
    """Fallback 결과를 생성한다.

    토지공시지가는 API로 조회하여 제공하고,
    건물시가표준액은 수동 확인이 필요함을 표시한다.

    Args:
        rank_config: Fallback Rank 설정
        query: 시세 조회 쿼리
        http_client: HTTP 클라이언트

    Returns:
        PriceServiceResult (price=0, requires_manual_input=True, raw_data에 토지공시지가 포함)
    """
    from app.domains.price.clients.realtyprice_client_api import RealtyPriceClient

    # 토지공시지가 조회 시도
    land_price_result = None
    try:
        realtyprice_client = RealtyPriceClient(http_client)
        land_price_result = await realtyprice_client.fetch_land_price(query)
    except Exception as e:
        logger.warning("[PRICE] 토지공시지가 조회 실패: %s", e)

    raw_data: dict = {
        "reason": "auto_price_unavailable",
        "required_action": "confirm_building_standard_price",
    }

    if land_price_result is not None:
        raw_data["land_price_per_sqm"] = land_price_result.price
        raw_data["land_price_source"] = "realtyprice"
        raw_data["land_price_type"] = land_price_result.price_type
        logger.info(
            "[PRICE] 토지공시지가 조회 성공: %d원/㎡, address=%s",
            land_price_result.price,
            query.address.road_address,
        )
    else:
        raw_data["land_price_per_sqm"] = None
        logger.warning(
            "[PRICE] 토지공시지가 조회 실패, 전체 수동 확인 필요: address=%s",
            query.address.road_address,
        )

    logger.warning(
        "[PRICE] Fallback 반환: rank=%d, address=%s",
        rank_config.rank,
        query.address.road_address,
    )

    return PriceServiceResult(
        source=PriceSource.FALLBACK_MANUAL.value,
        price=0,
        price_type=rank_config.description,
        rank=rank_config.rank,
        raw_data=raw_data,
        cached=False,
        requires_manual_input=True,
    )


def _create_client(
    source: PriceSource,
    http_client: httpx.AsyncClient,
    housing_type: HousingType | None = None,
) -> BaseClient | None:
    """PriceSource에 해당하는 클라이언트 인스턴스를 생성한다.

    Args:
        source: 시세 소스
        http_client: HTTP 클라이언트
        housing_type: 주택유형 (실거래가 API 키 선택에 사용)

    Returns:
        BaseClient 인스턴스 또는 None (미등록 소스)
    """
    # API 키가 필요하거나 특별한 초기화가 필요한 클라이언트는 직접 생성
    if source == PriceSource.REAL_TRANSACTION:
        from app.domains.price.clients.real_transaction_client import (
            RealTransactionClient,
        )

        api_key = _get_real_transaction_api_key(housing_type)
        return RealTransactionClient(http_client, api_key=api_key)

    if source == PriceSource.PRESALE:
        from app.domains.price.clients.presale_client import PresaleClient

        return PresaleClient(http_client, api_key=settings.KHUG_PRESALE_API_KEY)

    if source == PriceSource.RTECH:
        from app.domains.price.clients.rtech_client import RtechClient

        return RtechClient(http_client)

    if source == PriceSource.REALTYPRICE:
        from app.domains.price.clients.realtyprice_client_api import RealtyPriceClient

        return RealtyPriceClient(http_client)

    if source == PriceSource.SAFE_JEONSE:
        from app.domains.price.clients.safe_jeonse_client import SafeJeonseClient

        return SafeJeonseClient(http_client)

    if source == PriceSource.HOMETAX:
        from app.domains.price.clients.hometax_client import HometaxClient

        return HometaxClient(http_client)

    # 그 외 클라이언트는 ClientFactory 사용
    clients = ClientFactory.create_clients([source], http_client)
    return clients[0] if clients else None


def _get_real_transaction_api_key(housing_type: HousingType | None) -> str:
    """주택유형에 따른 실거래가 API 키를 반환한다.

    국토교통부 실거래가 API는 주택유형별로 서비스가 분리되어 있어
    각각 다른 API 키가 필요하다.

    Args:
        housing_type: 주택유형

    Returns:
        해당 주택유형의 실거래가 API 키
    """
    if housing_type is None:
        return settings.APART_MARKET_PRICE_API_KEY

    if housing_type == HousingType.APARTMENT:
        return settings.APART_MARKET_PRICE_API_KEY

    if housing_type == HousingType.OFFICETEL:
        return settings.OFFICETEL_MARKET_PRICE_API_KEY

    if housing_type.is_villa:
        return settings.ROW_HOUSE_MARKET_PRICE_API_KEY

    if housing_type.is_detached_like:
        return settings.DETACHED_HOUSE_MARKET_PRICE_API_KEY

    # 기본값
    return settings.APART_MARKET_PRICE_API_KEY


# ────────────────────────────────────────────────────────────────
# 유틸리티 함수
# ────────────────────────────────────────────────────────────────


def get_rank_description(rank: int, housing_type: HousingType) -> str:
    """Rank 번호와 주택유형에 해당하는 시세 소스 설명을 반환한다.

    Args:
        rank: Waterfall Rank 번호 (1~6)
        housing_type: 주택유형

    Returns:
        시세 소스 설명 문자열
    """
    ranks = get_waterfall_ranks(housing_type)
    for rank_config in ranks:
        if rank_config.rank == rank:
            return rank_config.description
    return "알수없음"
