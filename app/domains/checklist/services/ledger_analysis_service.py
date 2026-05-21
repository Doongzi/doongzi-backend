import uuid
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.exceptions import LedgerAnalysisNotReadyException
from app.domains.checklist.factory.item_keys import BUILDING_ANALYZE
from app.domains.checklist.ledger_analysis.schema import (
    get_parse_error_code,
    get_parse_status,
    get_parse_warnings,
    is_ready_building_ledger_payload,
)
from app.domains.checklist.ledger_analysis.normalizer import (
    normalize_building_ledger_payload,
)
from app.domains.checklist.ledger_analysis.rules import evaluate_rules
from app.domains.checklist.schemas import LLMReportData, LedgerAnalysisReadinessData
from app.domains.checklist.services.checklist_service import toggle_checklist_item
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.checklist import ChecklistStatus
from app.models.analysis import File, LLMReport
from app.models.enums import ChecklistStatusEnum, DocumentTypeEnum, FileRoleEnum
from app.models.nest import Nest

logger = logging.getLogger("checklist.ledger_analysis.service")
LEDGER_RULE_ENGINE_MODEL = "rule-engine:building_ledger.v1"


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


def _to_llm_report_data(report: LLMReport) -> LLMReportData:
    return LLMReportData(
        id=report.id,
        nest_id=report.nest_id,
        file_id=report.file_id,
        output_report=report.output_report,
        summary=report.summary,
        ai_model=report.ai_model,
        created_at=report.created_at,
    )


def _overall_status(items: list[dict[str, Any]]) -> str:
    statuses = {item.get("status") for item in items}
    if "DANGER" in statuses:
        return "DANGER"
    if "CAUTION" in statuses:
        return "CAUTION"
    if "UNKNOWN" in statuses:
        return "UNKNOWN"
    return "SAFE"


def _build_rule_report(
    file: File,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    rule_items = evaluate_rules(payload)
    summary = {
        "overall_status": _overall_status(rule_items),
        "danger_count": sum(1 for item in rule_items if item.get("status") == "DANGER"),
        "caution_count": sum(1 for item in rule_items if item.get("status") == "CAUTION"),
        "unknown_count": sum(1 for item in rule_items if item.get("status") == "UNKNOWN"),
    }
    output_report = {
        "schema_version": "ledger_report.v1",
        "source_schema_version": payload.get("schema_version"),
        "file": {
            "file_id": str(file.id),
            "ledger_type": file.ledger_type.value if file.ledger_type else None,
        },
        "summary": summary,
        "risk_items": rule_items,
        "evidence_snippets": payload.get("evidence_snippets", []),
        "parse_warnings": get_parse_warnings(payload),
    }
    return output_report, summary


async def _mark_ledger_analysis_success(
    db: AsyncSession,
    *,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID,
) -> None:
    source_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.id == source_status_id,
            ChecklistStatus.nest_id == nest_id,
        )
    )
    if source_status is None:
        logger.warning(
            "Ledger analysis source status missing: source_status_id=%s",
            source_status_id,
        )
        return
    if source_status.item_key != BUILDING_ANALYZE:
        logger.warning(
            "Ledger analysis source status item mismatch: source_status_id=%s, item_key=%s",
            source_status_id,
            source_status.item_key,
        )
        return
    if source_status.status == ChecklistStatusEnum.SUCCESS:
        return

    await toggle_checklist_item(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        status_id=source_status.id,
        status=ChecklistStatusEnum.SUCCESS,
    )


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


async def analyze_ledger(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID | None = None,
    use_llm: bool = False,
) -> LLMReportData:
    readiness = await get_ledger_analysis_readiness(db, nest_id, user_id)
    if not readiness.can_analyze or readiness.file_id is None:
        raise LedgerAnalysisNotReadyException()
    if use_llm:
        raise LedgerAnalysisNotReadyException(
            "건축물대장 LLM 보조 분석은 아직 지원하지 않습니다."
        )

    file = await db.get(File, readiness.file_id)
    if file is None:
        raise LedgerAnalysisNotReadyException()

    payload = normalize_building_ledger_payload(file.ocr_text)
    if payload is None:
        raise LedgerAnalysisNotReadyException()

    output_report, summary = _build_rule_report(file, payload)
    report = LLMReport(
        nest_id=nest_id,
        file_id=file.id,
        output_report=output_report,
        summary=summary,
        ai_model=LEDGER_RULE_ENGINE_MODEL,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)

    if source_status_id is not None:
        await _mark_ledger_analysis_success(
            db,
            nest_id=nest_id,
            user_id=user_id,
            source_status_id=source_status_id,
        )

    return _to_llm_report_data(report)
