"""InsuranceAnalysisReport 저장/조회 헬퍼."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.schemas import (
    IneligibleReasonData,
    InsuranceAnalysisDetail,
)
from app.models.enums import InsuranceStatusEnum
from app.models.price import InsuranceAnalysisReport


async def get_latest_insurance_report(
    db: AsyncSession, nest_id: uuid.UUID
) -> InsuranceAnalysisReport | None:
    """해당 둥지의 가장 최근 보증보험 리포트 1건을 조회한다."""
    stmt = (
        select(InsuranceAnalysisReport)
        .where(InsuranceAnalysisReport.nest_id == nest_id)
        .order_by(
            InsuranceAnalysisReport.created_at.desc(),
            InsuranceAnalysisReport.id.desc(),
        )
        .limit(1)
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def save_insurance_report(
    db: AsyncSession,
    *,
    nest_id: uuid.UUID,
    status: InsuranceStatusEnum,
    eligible: bool | None,
    ineligible_reasons: list[IneligibleReasonData],
    warnings: list[str],
    analysis: InsuranceAnalysisDetail,
) -> InsuranceAnalysisReport:
    """새 보증보험 리포트 row를 append한다 (upsert 아님, append-only)."""
    report = InsuranceAnalysisReport(
        nest_id=nest_id,
        status=status,
        eligible=eligible,
        ineligible_reasons={
            "reasons": [
                reason.model_dump(mode="json") for reason in ineligible_reasons
            ]
        },
        warnings=list(warnings),
        analysis=analysis.model_dump(mode="json"),
    )
    db.add(report)
    await db.flush()
    await db.commit()
    return report
