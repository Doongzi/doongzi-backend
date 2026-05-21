import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.ledger_analysis.schema import (
    get_parse_error_code,
    get_parse_status,
    get_parse_warnings,
    is_ready_building_ledger_payload,
)
from app.domains.checklist.schemas import LedgerAnalysisReadinessData
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File, LLMReport
from app.models.enums import DocumentTypeEnum, FileRoleEnum
from app.models.nest import Nest


async def _ensure_nest_owner(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    nest = await db.get(Nest, nest_id)
    if nest is None:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()


async def get_latest_primary_ledger_file(
    db: AsyncSession,
    nest_id: uuid.UUID,
) -> File | None:
    result = await db.execute(
        select(File)
        .where(
            File.nest_id == nest_id,
            File.document_type == DocumentTypeEnum.LEDGER,
            File.file_role == FileRoleEnum.PRIMARY,
            File.s3_url.is_not(None),
        )
        .order_by(File.created_at.desc(), File.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _get_latest_ledger_report(
    db: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
) -> LLMReport | None:
    result = await db.execute(
        select(LLMReport)
        .where(
            LLMReport.nest_id == nest_id,
            LLMReport.file_id == file_id,
        )
        .order_by(LLMReport.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_ledger_analysis_readiness(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> LedgerAnalysisReadinessData:
    await _ensure_nest_owner(db, nest_id, user_id)

    file = await get_latest_primary_ledger_file(db, nest_id)
    if file is None:
        return LedgerAnalysisReadinessData(
            has_file=False,
            can_analyze=False,
            reason="NO_FILE",
        )

    latest_report = await _get_latest_ledger_report(db, nest_id, file.id)
    payload = file.ocr_text
    parse_status = get_parse_status(payload)
    parse_error_code = get_parse_error_code(payload)
    parse_warnings = get_parse_warnings(payload)

    base = {
        "has_file": True,
        "file_id": file.id,
        "parse_status": parse_status,
        "parse_error_code": parse_error_code,
        "parse_warnings": parse_warnings,
        "latest_report_id": latest_report.id if latest_report else None,
        "latest_report_created_at": latest_report.created_at if latest_report else None,
    }

    if parse_status == "FAILED":
        return LedgerAnalysisReadinessData(
            **base,
            can_analyze=False,
            reason="PARSE_FAILED",
        )

    if parse_status == "PENDING":
        return LedgerAnalysisReadinessData(
            **base,
            can_analyze=False,
            reason="PARSE_PENDING",
        )

    if is_ready_building_ledger_payload(payload):
        return LedgerAnalysisReadinessData(
            **base,
            can_analyze=True,
            reason="READY",
        )

    return LedgerAnalysisReadinessData(
        **base,
        can_analyze=False,
        reason="NO_PARSED_TEXT",
    )
