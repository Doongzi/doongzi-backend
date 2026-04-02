"""관리자용 시세 소스 전체 조회 테스트.

Waterfall 로직과 달리 모든 소스에 대해 개별 조회하여 결과를 비교한다.
관리자가 각 API 소스의 상태와 가격을 한눈에 파악할 수 있다.

실행 방법:
    uv run pytest tests/domains/price/test_all_sources_admin.py -m admin -v -s

주의: 이 테스트는 모든 외부 API를 호출하므로 실행 시간이 길 수 있다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from app.domains.price.address import ResolvedAddress
from app.domains.price.clients.juso_client import JusoClient
from app.domains.price.enums import HousingType, PriceSource
from app.domains.price.schemas import EnrichedPriceQuery
from app.domains.price.service import (
    get_waterfall_ranks,
    OFFICIAL_PRICE_MULTIPLIER,
    HOMETAX_PRICE_MULTIPLIER,
)


# ────────────────────────────────────────────────────────────────
# 결과 데이터 구조
# ────────────────────────────────────────────────────────────────


@dataclass
class SourceResult:
    """개별 소스 조회 결과."""

    source: PriceSource
    success: bool
    price: int | None = None
    adjusted_price: int | None = None  # 배율 적용 후 가격
    price_type: str | None = None
    error: str | None = None
    raw_data: dict | None = None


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
# 개별 소스 조회 헬퍼 함수
# ────────────────────────────────────────────────────────────────


async def fetch_from_rtech(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> SourceResult:
    """R-Tech 시세 조회."""
    from app.domains.price.clients.rtech_client import RtechClient

    try:
        client = RtechClient(http_client)

        # 최저층이면 하한가, 아니면 산술평균
        if query.is_lowest_floor():
            result = await client.fetch_price(query)
        else:
            result = await client.fetch_price_average(query)

        if result:
            return SourceResult(
                source=PriceSource.RTECH,
                success=True,
                price=result.price,
                adjusted_price=result.price,  # R-Tech는 배율 없음
                price_type=result.price_type,
                raw_data=result.raw_data,
            )
        return SourceResult(
            source=PriceSource.RTECH,
            success=False,
            error="조회 결과 없음",
        )
    except Exception as e:
        return SourceResult(
            source=PriceSource.RTECH,
            success=False,
            error=str(e),
        )


async def fetch_from_realtyprice(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
    apply_multiplier: bool = True,
) -> SourceResult:
    """공동주택 공시가격 조회."""
    from app.domains.price.clients.realtyprice_client_api import RealtyPriceClient

    try:
        client = RealtyPriceClient(http_client)
        result = await client.fetch_price(query)

        if result:
            adjusted = (
                int(result.price * OFFICIAL_PRICE_MULTIPLIER)
                if apply_multiplier
                else result.price
            )
            return SourceResult(
                source=PriceSource.REALTYPRICE,
                success=True,
                price=result.price,
                adjusted_price=adjusted,
                price_type=result.price_type,
                raw_data=result.raw_data,
            )
        return SourceResult(
            source=PriceSource.REALTYPRICE,
            success=False,
            error="조회 결과 없음",
        )
    except Exception as e:
        return SourceResult(
            source=PriceSource.REALTYPRICE,
            success=False,
            error=str(e),
        )


async def fetch_from_safe_jeonse(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> SourceResult:
    """안심전세 참고시세 조회."""
    from app.domains.price.clients.safe_jeonse_client import SafeJeonseClient

    try:
        client = SafeJeonseClient(http_client)
        result = await client.fetch_price(query)

        if result:
            return SourceResult(
                source=PriceSource.SAFE_JEONSE,
                success=True,
                price=result.price,
                adjusted_price=result.price,
                price_type=result.price_type,
                raw_data=result.raw_data,
            )
        return SourceResult(
            source=PriceSource.SAFE_JEONSE,
            success=False,
            error="조회 결과 없음",
        )
    except Exception as e:
        return SourceResult(
            source=PriceSource.SAFE_JEONSE,
            success=False,
            error=str(e),
        )


async def fetch_from_real_transaction(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> SourceResult:
    """실거래가 조회."""
    from app.core.config import get_settings
    from app.domains.price.clients.real_transaction_client import RealTransactionClient

    settings = get_settings()

    # 주택유형별 API 키 선택
    if query.housing_type == HousingType.APARTMENT:
        api_key = settings.APART_MARKET_PRICE_API_KEY
    elif query.housing_type == HousingType.OFFICETEL:
        api_key = settings.OFFICETEL_MARKET_PRICE_API_KEY
    elif query.housing_type.is_villa:
        api_key = settings.ROW_HOUSE_MARKET_PRICE_API_KEY
    elif query.housing_type.is_detached_like:
        api_key = settings.DETACHED_HOUSE_MARKET_PRICE_API_KEY
    else:
        api_key = settings.APART_MARKET_PRICE_API_KEY

    try:
        client = RealTransactionClient(http_client, api_key=api_key)
        result = await client.fetch_price(query)

        if result:
            return SourceResult(
                source=PriceSource.REAL_TRANSACTION,
                success=True,
                price=result.price,
                adjusted_price=result.price,
                price_type=result.price_type,
                raw_data=result.raw_data,
            )
        return SourceResult(
            source=PriceSource.REAL_TRANSACTION,
            success=False,
            error="조회 결과 없음",
        )
    except Exception as e:
        return SourceResult(
            source=PriceSource.REAL_TRANSACTION,
            success=False,
            error=str(e),
        )


async def fetch_from_hometax(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> SourceResult:
    """국세청 기준시가 조회 (오피스텔용)."""
    from app.domains.price.clients.hometax_client import HometaxClient

    try:
        client = HometaxClient(http_client)
        result = await client.fetch_price(query)

        if result:
            # 국세청 기준시가는 ㎡당 가격 → 전용면적 곱하고 140% 적용
            base_price = result.price
            area_applied = int(base_price * query.exclusive_area)
            adjusted = int(area_applied * HOMETAX_PRICE_MULTIPLIER)
            return SourceResult(
                source=PriceSource.HOMETAX,
                success=True,
                price=result.price,
                adjusted_price=adjusted,
                price_type=f"{result.price_type} (×{query.exclusive_area}㎡×140%)",
                raw_data=result.raw_data,
            )
        return SourceResult(
            source=PriceSource.HOMETAX,
            success=False,
            error="조회 결과 없음",
        )
    except Exception as e:
        return SourceResult(
            source=PriceSource.HOMETAX,
            success=False,
            error=str(e),
        )


async def fetch_from_presale(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> SourceResult:
    """분양가격 조회."""
    from app.core.config import get_settings
    from app.domains.price.clients.presale_client import PresaleClient

    settings = get_settings()

    try:
        client = PresaleClient(http_client, api_key=settings.KHUG_PRESALE_API_KEY)
        result = await client.fetch_price(query)

        if result:
            adjusted = int(result.price * 0.9)  # 분양가 90%
            return SourceResult(
                source=PriceSource.PRESALE,
                success=True,
                price=result.price,
                adjusted_price=adjusted,
                price_type=f"{result.price_type} (×90%)",
                raw_data=result.raw_data,
            )
        return SourceResult(
            source=PriceSource.PRESALE,
            success=False,
            error="조회 결과 없음",
        )
    except Exception as e:
        return SourceResult(
            source=PriceSource.PRESALE,
            success=False,
            error=str(e),
        )


async def fetch_land_price(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> SourceResult:
    """토지 공시지가 조회 (Fallback용)."""
    from app.domains.price.clients.realtyprice_client_api import RealtyPriceClient

    try:
        client = RealtyPriceClient(http_client)
        result = await client.fetch_land_price(query)

        if result:
            return SourceResult(
                source=PriceSource.FALLBACK_MANUAL,
                success=True,
                price=result.price,
                adjusted_price=result.price,
                price_type="토지공시지가 (㎡당)",
                raw_data=result.raw_data,
            )
        return SourceResult(
            source=PriceSource.FALLBACK_MANUAL,
            success=False,
            error="조회 결과 없음",
        )
    except Exception as e:
        return SourceResult(
            source=PriceSource.FALLBACK_MANUAL,
            success=False,
            error=str(e),
        )


# ────────────────────────────────────────────────────────────────
# 전체 소스 조회 함수
# ────────────────────────────────────────────────────────────────


async def fetch_all_sources(
    http_client: httpx.AsyncClient,
    query: EnrichedPriceQuery,
) -> list[SourceResult]:
    """모든 소스에서 시세를 조회한다.

    주택유형에 따라 해당하는 모든 소스를 순회하며 개별 조회한다.
    Waterfall과 달리 첫 번째 성공에서 멈추지 않고 모든 소스를 시도한다.
    """
    results: list[SourceResult] = []
    housing_type = query.housing_type

    # 1. RTECH (아파트/오피스텔만)
    if housing_type.is_group_a():
        results.append(await fetch_from_rtech(http_client, query))

    # 2. REALTYPRICE (공동주택 공시가격)
    results.append(
        await fetch_from_realtyprice(http_client, query, apply_multiplier=True)
    )

    # 3. HOMETAX (오피스텔만)
    if housing_type == HousingType.OFFICETEL:
        results.append(await fetch_from_hometax(http_client, query))

    # 4. SAFE_JEONSE (단독/다가구 제외)
    if not housing_type.is_detached_like:
        results.append(await fetch_from_safe_jeonse(http_client, query))

    # 5. REAL_TRANSACTION (모든 유형)
    results.append(await fetch_from_real_transaction(http_client, query))

    # 6. PRESALE (아파트/오피스텔만, 준공 1년 미경과 시)
    if housing_type.is_group_a() and query.is_within_one_year_of_completion():
        results.append(await fetch_from_presale(http_client, query))

    # 7. 토지 공시지가 (Fallback 참고용)
    results.append(await fetch_land_price(http_client, query))

    return results


def print_results_table(
    query: EnrichedPriceQuery,
    results: list[SourceResult],
) -> None:
    """조회 결과를 테이블 형식으로 출력한다."""
    addr = query.address

    print(f"\n{'=' * 100}")
    print("[전체 소스 조회 결과]")
    print(f"{'=' * 100}")
    print(f"  주소: {addr.road_address}")
    print(f"  건물명: {addr.building_name}")
    print(f"  주택유형: {query.housing_type.value}")
    print(f"  전용면적: {query.exclusive_area}㎡")
    if query.floor:
        print(f"  층수: {query.floor}층")
    print(f"  동/호: {query.dong or '-'}동 {query.ho or '-'}호")
    print(f"{'=' * 100}")
    print()

    # 테이블 헤더
    print(
        f"  {'Rank':<6} {'소스':<18} {'상태':<8} {'원가격':>18} {'적용가격':>18} {'비고':<25}"
    )
    print(f"  {'-' * 6} {'-' * 18} {'-' * 8} {'-' * 18} {'-' * 18} {'-' * 25}")

    # Waterfall ranks 가져오기
    ranks = get_waterfall_ranks(query.housing_type)
    rank_map = {r.source: r.rank for r in ranks}

    # 결과 출력 (Rank 순으로 정렬)
    sorted_results = sorted(
        results,
        key=lambda r: rank_map.get(r.source, 99),
    )

    for r in sorted_results:
        rank = rank_map.get(r.source, "-")
        source_name = r.source.value
        status = "✓ 성공" if r.success else "✗ 실패"

        if r.success:
            raw_price = f"{r.price:,}" if r.price else "-"
            adj_price = f"{r.adjusted_price:,}" if r.adjusted_price else "-"
            note = r.price_type or ""
        else:
            raw_price = "-"
            adj_price = "-"
            note = r.error or "조회 실패"

        # 긴 비고 자르기
        if len(note) > 23:
            note = note[:20] + "..."

        print(
            f"  {str(rank):<6} {source_name:<18} {status:<8} {raw_price:>18} {adj_price:>18} {note:<25}"
        )

    print()

    # 요약
    success_count = sum(1 for r in results if r.success)
    print(
        "  ─────────────────────────────────────────────────────────────────────────────────────────────"
    )
    print(f"  총 {len(results)}개 소스 중 {success_count}개 조회 성공")

    # 최저가/최고가 (성공한 것 중, fallback 제외)
    successful = [
        r
        for r in results
        if r.success and r.adjusted_price and r.source != PriceSource.FALLBACK_MANUAL
    ]
    if successful:
        min_result = min(successful, key=lambda r: r.adjusted_price)
        max_result = max(successful, key=lambda r: r.adjusted_price)
        print(
            f"  최저가: {min_result.adjusted_price:,}원 ({min_result.adjusted_price / 100_000_000:.2f}억) - {min_result.source.value}"
        )
        print(
            f"  최고가: {max_result.adjusted_price:,}원 ({max_result.adjusted_price / 100_000_000:.2f}억) - {max_result.source.value}"
        )

        if len(successful) >= 2:
            prices = [r.adjusted_price for r in successful]
            avg_price = sum(prices) // len(prices)
            variance = max_result.adjusted_price - min_result.adjusted_price
            variance_pct = (variance / avg_price) * 100 if avg_price else 0
            print(f"  평균가: {avg_price:,}원 ({avg_price / 100_000_000:.2f}억)")
            print(f"  편차: {variance:,}원 ({variance_pct:.1f}%)")
            if variance_pct > 50:
                print(f"  ⚠️  경고: 소스 간 가격 편차가 {variance_pct:.1f}%로 큽니다.")

    print(f"{'=' * 100}")


# ────────────────────────────────────────────────────────────────
# 주소 resolve 헬퍼
# ────────────────────────────────────────────────────────────────


async def resolve_address(keyword: str, include_coord: bool = True) -> ResolvedAddress:
    """주소를 resolve한다."""
    search_key, coord_key = load_juso_api_keys()
    async with httpx.AsyncClient(timeout=30.0) as http:
        juso = JusoClient(http, search_key, coord_key)
        return await juso.resolve(keyword=keyword, include_coord=include_coord)


# ────────────────────────────────────────────────────────────────
# 관리자용 테스트
# ────────────────────────────────────────────────────────────────


@pytest.mark.admin
class TestAllSourcesAdmin:
    """관리자용 전체 소스 조회 테스트.

    모든 시세 소스를 개별 호출하여 결과를 비교한다.
    Waterfall 로직과 달리 첫 성공에서 멈추지 않는다.
    """

    @pytest.mark.asyncio
    async def test_apartment_all_sources(self):
        """아파트 전체 소스 조회 - 쌍용자이."""
        address = await resolve_address("충청남도 천안시 서북구 월봉1길 15")
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=114.0,
            dong="107",
            ho="802",
            floor=8,
        )

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            results = await fetch_all_sources(http_client, query)

        print_results_table(query, results)
        assert any(r.success for r in results), "모든 소스 조회 실패"

    @pytest.mark.asyncio
    async def test_officetel_all_sources(self):
        """오피스텔 전체 소스 조회 - 어진재."""
        address = await resolve_address("서울특별시 동대문구 회기로 14")
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.OFFICETEL,
            exclusive_area=16.0,
            dong=None,
            ho="601",
            floor=6,
        )

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            results = await fetch_all_sources(http_client, query)

        print_results_table(query, results)
        assert any(r.success for r in results), "모든 소스 조회 실패"

    @pytest.mark.asyncio
    async def test_villa_all_sources(self):
        """연립다세대 전체 소스 조회 - 기주빌라."""
        address = await resolve_address("서울특별시 성북구 고려대로12길 65-4")
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.VILLA,
            exclusive_area=55.0,
            dong=None,
            ho="302",
            floor=3,
        )

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            results = await fetch_all_sources(http_client, query)

        print_results_table(query, results)
        assert any(r.success for r in results), "모든 소스 조회 실패"

    @pytest.mark.asyncio
    async def test_detached_all_sources(self):
        """단독주택 전체 소스 조회 - 어반뷰타운하우스."""
        address = await resolve_address("경기도 화성시 동탄구 금반1길 34")
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.DETACHED,
            exclusive_area=120.0,
            dong="103",
            ho=None,
            floor=None,
        )

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            results = await fetch_all_sources(http_client, query)

        print_results_table(query, results)
        assert any(r.success for r in results), "모든 소스 조회 실패"
