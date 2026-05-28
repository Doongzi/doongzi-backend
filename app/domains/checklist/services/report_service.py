"""
등기부등본 LLM 리포트 조회와 분석 준비 상태 계산 서비스.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.schemas import LLMReportData, RegistryLlmReadinessData
from app.domains.checklist.services.ledger_analysis_service import (
    get_latest_primary_ledger_file,
)
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File, LLMReport
from app.models.enums import DocumentTypeEnum, TaskStatusEnum
from app.models.nest import Nest
from app.models.ocr import OcrTask


async def _ensure_nest_owner(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """
    Input:
        db (AsyncSession): 비동기 데이터베이스 세션
        nest_id (uuid.UUID): 검증 대상 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID

    Output:
        None

    Exception:
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 둥지 존재 여부와 소유 권한을 검증합니다.
    """
    nest = await db.get(Nest, nest_id)
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()


def _to_llm_report_data(report: LLMReport) -> LLMReportData:
    """
    Input:
        report (LLMReport): 변환 대상 ORM 객체

    Output:
        LLMReportData: API 응답에 사용하는 pydantic 스키마

    Description:
        - LLMReport ORM 객체의 필드를 그대로 응답 스키마에 매핑합니다.
    """
    return LLMReportData(
        id=report.id,
        nest_id=report.nest_id,
        file_id=report.file_id,
        output_report=report.output_report,
        summary=report.summary,
        ai_model=report.ai_model,
        created_at=report.created_at,
    )


async def get_latest_registry_file(
    db: AsyncSession,
    nest_id: uuid.UUID,
) -> File | None:
    """
    Input:
        db (AsyncSession): 비동기 데이터베이스 세션
        nest_id (uuid.UUID): 조회 대상 둥지 ID

    Output:
        File | None: 해당 둥지의 최신 REGISTRY 파일, 없으면 None

    Description:
        - document_type=REGISTRY 파일 중 created_at 기준 최신 1건을 반환합니다.
    """
    result = await db.execute(
        select(File)
        .where(
            File.nest_id == nest_id,
            File.document_type == DocumentTypeEnum.REGISTRY,
        )
        .order_by(File.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_latest_registry_llm_report(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> LLMReportData | None:
    """
    Input:
        - db (AsyncSession): 비동기 데이터베이스 세션
        - nest_id (uuid.UUID): 조회 대상 둥지 ID
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        - LLMReportData | None: 최신 REGISTRY 파일 기준 최신 LLM 리포트, 없으면 None

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 분석을 새로 트리거하지 않고 DB에 저장된 최신 리포트만 조회합니다.
        - cooldown/rate-limit Redis 키를 읽거나 갱신하지 않습니다.
    """
    await _ensure_nest_owner(db, nest_id, user_id)

    file = await get_latest_registry_file(db, nest_id)
    if not file:
        return None

    result = await db.execute(
        select(LLMReport)
        .where(
            LLMReport.nest_id == nest_id,
            LLMReport.file_id == file.id,
        )
        .order_by(LLMReport.created_at.desc())
        .limit(1)
    )
    report = result.scalar_one_or_none()
    if report is None:
        return None

    return _to_llm_report_data(report)


async def get_registry_llm_report(
    db: AsyncSession,
    nest_id: uuid.UUID,
    report_id: uuid.UUID,
    user_id: uuid.UUID,
) -> LLMReportData | None:
    """
    Input:
        - db (AsyncSession): 비동기 데이터베이스 세션
        - nest_id (uuid.UUID): report가 속해야 하는 둥지 ID
        - report_id (uuid.UUID): 조회할 LLMReport ID
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        - LLMReportData | None: 단건 리포트, 없으면 None

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 둥지 권한 검증 후 해당 둥지에 속한 특정 LLM 리포트만 반환합니다.
        - 리포트가 없으면 None을 반환하며, 라우터에서 LLMReportNotFoundException으로 변환합니다.
    """
    await _ensure_nest_owner(db, nest_id, user_id)

    result = await db.execute(
        select(LLMReport).where(
            LLMReport.id == report_id,
            LLMReport.nest_id == nest_id,
        )
    )
    report = result.scalar_one_or_none()
    if report is None:
        return None

    return _to_llm_report_data(report)


async def get_latest_ledger_report(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> LLMReportData | None:
    await _ensure_nest_owner(db, nest_id, user_id)

    file = await get_latest_primary_ledger_file(db, nest_id)
    if file is None:
        return None

    result = await db.execute(
        select(LLMReport)
        .where(
            LLMReport.nest_id == nest_id,
            LLMReport.file_id == file.id,
        )
        .order_by(LLMReport.created_at.desc())
        .limit(1)
    )
    report = result.scalar_one_or_none()
    if report is None:
        return None
    return _to_llm_report_data(report)


async def get_ledger_report(
    db: AsyncSession,
    nest_id: uuid.UUID,
    report_id: uuid.UUID,
    user_id: uuid.UUID,
) -> LLMReportData | None:
    await _ensure_nest_owner(db, nest_id, user_id)

    result = await db.execute(
        select(LLMReport)
        .join(File, LLMReport.file_id == File.id)
        .where(
            LLMReport.id == report_id,
            LLMReport.nest_id == nest_id,
            File.document_type == DocumentTypeEnum.LEDGER,
        )
        .limit(1)
    )
    report = result.scalar_one_or_none()
    if report is None:
        return None
    return _to_llm_report_data(report)


async def get_registry_llm_readiness(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> RegistryLlmReadinessData:
    """
    Input:
        - db (AsyncSession): 비동기 데이터베이스 세션
        - nest_id (uuid.UUID): 분석 준비 상태를 확인할 둥지 ID
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        - RegistryLlmReadinessData: 최신 REGISTRY 파일, OCR 상태, 리포트 메타 정보

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 최신 REGISTRY 파일 기준으로 LLM 분석 가능 여부를 판단합니다.
        - 분석을 새로 트리거하지 않고 OCR/리포트 상태만 조회합니다.
    """
    await _ensure_nest_owner(db, nest_id, user_id)

    file = await get_latest_registry_file(db, nest_id)
    if file is None:
        return RegistryLlmReadinessData(
            has_file=False,
            can_analyze=False,
            reason="NO_FILE",
        )

    report_result = await db.execute(
        select(LLMReport)
        .where(
            LLMReport.nest_id == nest_id,
            LLMReport.file_id == file.id,
        )
        .order_by(LLMReport.created_at.desc())
        .limit(1)
    )
    latest_report = report_result.scalar_one_or_none()

    if file.ocr_text:
        return RegistryLlmReadinessData(
            has_file=True,
            file_id=file.id,
            can_analyze=True,
            reason="READY",
            latest_report_id=latest_report.id if latest_report else None,
            latest_report_created_at=latest_report.created_at
            if latest_report
            else None,
        )

    ocr_result = await db.execute(
        select(OcrTask)
        .where(OcrTask.file_id == file.id)
        .order_by(OcrTask.created_at.desc())
        .limit(1)
    )
    ocr_task = ocr_result.scalar_one_or_none()
    if ocr_task is None:
        return RegistryLlmReadinessData(
            has_file=True,
            file_id=file.id,
            can_analyze=False,
            reason="NO_OCR_TASK",
            latest_report_id=latest_report.id if latest_report else None,
            latest_report_created_at=latest_report.created_at
            if latest_report
            else None,
        )

    if ocr_task.status == TaskStatusEnum.FAILED:
        reason = "OCR_FAILED"
    elif ocr_task.status == TaskStatusEnum.SUCCESS:
        reason = "NO_OCR_TEXT"
    else:
        reason = "OCR_PENDING"

    return RegistryLlmReadinessData(
        has_file=True,
        file_id=file.id,
        ocr_task_id=ocr_task.id,
        ocr_status=ocr_task.status,
        ocr_error_code=ocr_task.error_code,
        can_analyze=False,
        reason=reason,
        latest_report_id=latest_report.id if latest_report else None,
        latest_report_created_at=latest_report.created_at if latest_report else None,
    )
