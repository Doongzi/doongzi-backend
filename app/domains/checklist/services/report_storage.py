"""UnderwaterRiskReport 저장/조회 헬퍼.

깡통전세 분석 결과를 UnderwaterRiskReport에 append-only로 저장하고,
최신 1건을 조회한다.

- append-only: nest별 unique 제약이 없으므로 호출마다 새 row를 생성한다.
- 최신 조회: created_at desc, id desc 기준 상위 1건.
- 재확인 기준: created_at이 REPORT_STALE_DAYS 경과하면 stale 처리.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PropertyTypeEnum, RiskLevelEnum
from app.models.price import UnderwaterRiskReport

REPORT_STALE_DAYS: int = 7
"""리포트가 stale로 판정되는 기준 일수. 초과 시 재확인이 필요하다."""

# ────────────────────────────────────────────────────────────────
# 위험 등급 임계값 (gap_ratio 기준, % 단위) — ERD 정의와 일치
# gap_ratio = (시세 - 보증금) / 시세 × 100
#   SAFE:     gap_ratio ≥ 30
#   CAUTION:  20 ≤ gap_ratio < 30
#   DANGER:    0 < gap_ratio < 20
#   CRITICAL: gap_ratio ≤ 0
# ────────────────────────────────────────────────────────────────

GAP_RATIO_SAFE: float = 30.0
GAP_RATIO_CAUTION: float = 20.0
GAP_RATIO_DANGER: float = 0.0


def calculate_risk_level(gap_ratio: float) -> RiskLevelEnum:
    """gap_ratio(%) 기준으로 위험 등급을 판정한다 (ERD 정의)."""
    if gap_ratio >= GAP_RATIO_SAFE:
        return RiskLevelEnum.SAFE
    if gap_ratio >= GAP_RATIO_CAUTION:
        return RiskLevelEnum.CAUTION
    if gap_ratio > GAP_RATIO_DANGER:
        return RiskLevelEnum.DANGER
    return RiskLevelEnum.CRITICAL


async def get_latest_risk_report(
    db: AsyncSession, nest_id: uuid.UUID
) -> UnderwaterRiskReport | None:
    """해당 둥지의 가장 최근 깡통전세 리포트 1건을 조회한다."""
    stmt = (
        select(UnderwaterRiskReport)
        .where(UnderwaterRiskReport.nest_id == nest_id)
        .order_by(
            UnderwaterRiskReport.created_at.desc(),
            UnderwaterRiskReport.id.desc(),
        )
        .limit(1)
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


def is_report_stale(created_at: datetime, days: int = REPORT_STALE_DAYS) -> bool:
    """생성 시각이 기준 일수를 초과했는지 여부."""
    threshold = datetime.now(timezone.utc) - timedelta(days=days)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at < threshold


def is_stale(report: UnderwaterRiskReport, days: int = REPORT_STALE_DAYS) -> bool:
    """리포트가 기준 일수를 초과했는지 여부."""
    return is_report_stale(report.created_at, days)


async def save_risk_report(
    db: AsyncSession,
    *,
    nest_id: uuid.UUID,
    housing_type: PropertyTypeEnum,
    address_road: str,
    deposit: int,
    rent: int,
    estimated_price: int,
    price_source: str,
    price_rank_used: int,
    gap_amount: int,
    gap_ratio: float,
    risk_level: RiskLevelEnum,
    risk_description: str | None,
    warnings: list[str],
) -> UnderwaterRiskReport:
    """새 깡통전세 리포트 row를 append한다 (upsert 아님, append-only)."""
    report = UnderwaterRiskReport(
        nest_id=nest_id,
        housing_type=housing_type,
        address_road=address_road,
        deposit=deposit,
        rent=rent,
        estimated_price=estimated_price,
        price_source=price_source,
        price_rank_used=price_rank_used,
        gap_amount=gap_amount,
        gap_ratio=gap_ratio,
        risk_level=risk_level,
        risk_description=risk_description,
        warnings=list(warnings),
    )
    db.add(report)
    await db.flush()
    await db.commit()
    return report
