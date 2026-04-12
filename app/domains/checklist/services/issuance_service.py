import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_app import celery_app
from app.core.exceptions import InternalServerErrorException
from app.domains.checklist.exceptions import (
    IssuanceTaskNotFoundException,
    OcrTaskNotFoundException,
)
from app.models.ocr import OcrTask
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.enums import (
    DocumentTypeEnum,
    IssuanceErrorCodeEnum,
    IssuanceTriggeredByEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest

logger = logging.getLogger("checklist.issuance.service")
PENDING_ISSUANCE_TASK_TIMEOUT = timedelta(minutes=5)
ISSUANCE_TASK_NAMES = {
    DocumentTypeEnum.REGISTRY: "issuance.issue_registry_task",
    DocumentTypeEnum.LEDGER: "issuance.issue_ledger_task",
}


def _is_stale_pending_task(issuance_task: IssuanceTask, now: datetime) -> bool:
    """
    Input:
        - issuance_task (IssuanceTask): stale 여부를 확인할 발급 작업 레코드
        - now (datetime): 현재 UTC 기준 시각

    Output:
        - bool: PENDING 상태 작업이 stale timeout을 초과했으면 True

    Exception:
        - 없음

    Description:
        - PENDING 상태가 아니면 stale 검사 대상이 아니므로 False를 반환합니다.
        - `created_at`이 naive datetime이면 UTC로 간주해 비교합니다.
        - 현재 시각과 생성 시각 차이가 `PENDING_ISSUANCE_TASK_TIMEOUT` 이상이면 stale로 판단합니다.
    """
    if issuance_task.status != TaskStatusEnum.PENDING:
        return False

    created_at = issuance_task.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    return now - created_at >= PENDING_ISSUANCE_TASK_TIMEOUT


def _maybe_upgrade_to_manual(
    task: IssuanceTask,
    triggered_by: IssuanceTriggeredByEnum,
) -> bool:
    """
    자동 발급 태스크를 수동 요청이 재사용할 때 triggered_by를 MANUAL로 승격합니다.

    Input:
        - task (IssuanceTask): 승격 대상 발급 작업 레코드
        - triggered_by (IssuanceTriggeredByEnum): 현재 요청의 발급 구분

    Output:
        - bool: 승격이 실제로 수행되었으면 True

    Exception:
        - 없음

    Description:
        - triggered_by가 MANUAL이고 기존 태스크가 AUTO인 경우에만 MANUAL로 변경합니다.
        - commit은 호출부에서 책임집니다.
    """
    if (
        triggered_by == IssuanceTriggeredByEnum.MANUAL
        and task.triggered_by == IssuanceTriggeredByEnum.AUTO
    ):
        task.triggered_by = IssuanceTriggeredByEnum.MANUAL
        return True
    return False


async def request_issuance(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
    triggered_by: IssuanceTriggeredByEnum = IssuanceTriggeredByEnum.AUTO,
) -> IssuanceTask:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): 발급 대상 둥지 ID
        - user_id (uuid.UUID): 발급 요청 사용자 ID
        - doc_type (DocumentTypeEnum): 발급할 문서 종류
        - triggered_by (IssuanceTriggeredByEnum): 자동(둥지 생성) 또는 수동(사용자 요청) 발급 구분

    Output:
        - IssuanceTask: 새로 생성했거나 재사용한 발급 작업 레코드

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        - InternalServerErrorException(500): Celery 작업 dispatch에 실패한 경우

    Description:
        - 둥지 존재 여부와 소유 권한을 먼저 검증합니다.
        - 건축물대장(LEDGER)은 이미 SUCCESS인 작업이 있으면 해당 작업을 그대로 반환합니다.
        - PROCESSING 작업이 있으면 해당 작업을 재사용합니다.
        - PENDING 작업이 있으면 stale 여부를 다시 확인해 재사용하거나 FAILED로 마감합니다.
        - 진행 중인 작업(PENDING/PROCESSING)을 수동 요청이 재사용하면 triggered_by를 MANUAL로 승격합니다.
        - 재사용 가능한 작업이 없으면 새 `IssuanceTask`를 생성하고 Celery 발급 작업을 dispatch합니다.
    """
    nest_result = await db.execute(
        select(Nest).where(Nest.id == nest_id).with_for_update()
    )
    nest = nest_result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    # 건축물대장은 변경이 거의 없으므로 SUCCESS 태스크 재사용
    # 등기부등본은 계약 과정에서 재발급이 필요하므로 재사용하지 않음
    if doc_type == DocumentTypeEnum.LEDGER:
        success_task_result = await db.execute(
            select(IssuanceTask)
            .where(
                IssuanceTask.nest_id == nest_id,
                IssuanceTask.document_type == doc_type,
                IssuanceTask.status == TaskStatusEnum.SUCCESS,
            )
            .order_by(IssuanceTask.created_at.desc())
            .limit(1)
        )
        success_task = success_task_result.scalar_one_or_none()
        if success_task is not None:
            logger.info(
                "Reusing successful issuance task: nest_id=%s, doc_type=%s, task_id=%s",
                nest_id,
                doc_type,
                success_task.id,
            )
            return success_task

    active_task_result = await db.execute(
        select(IssuanceTask)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == doc_type,
            IssuanceTask.status.in_(
                (TaskStatusEnum.PROCESSING, TaskStatusEnum.PENDING)
            ),
        )
        .order_by(
            case(
                (IssuanceTask.status == TaskStatusEnum.PROCESSING, 0),
                else_=1,
            ),
            IssuanceTask.created_at.desc(),
        )
        .limit(1)
    )
    active_task = active_task_result.scalar_one_or_none()
    if active_task is not None:
        if active_task.status == TaskStatusEnum.PROCESSING:
            if _maybe_upgrade_to_manual(active_task, triggered_by):
                await db.commit()
            logger.info(
                "Reusing processing issuance task: nest_id=%s, doc_type=%s, task_id=%s",
                nest_id,
                doc_type,
                active_task.id,
            )
            return active_task

        now = datetime.now(timezone.utc)
        if not _is_stale_pending_task(active_task, now):
            if _maybe_upgrade_to_manual(active_task, triggered_by):
                await db.commit()
            logger.info(
                "Reusing pending issuance task: nest_id=%s, doc_type=%s, task_id=%s",
                nest_id,
                doc_type,
                active_task.id,
            )
            return active_task

        stale_pending_task_result = await db.execute(
            select(IssuanceTask)
            .where(IssuanceTask.id == active_task.id)
            .with_for_update()
        )
        stale_pending_task = stale_pending_task_result.scalar_one_or_none()
        if stale_pending_task is not None:
            if stale_pending_task.status == TaskStatusEnum.PROCESSING:
                if _maybe_upgrade_to_manual(stale_pending_task, triggered_by):
                    await db.commit()
                logger.info(
                    "Reusing processing issuance task after stale recheck: nest_id=%s, doc_type=%s, task_id=%s",
                    nest_id,
                    doc_type,
                    stale_pending_task.id,
                )
                return stale_pending_task

            if (
                stale_pending_task.status == TaskStatusEnum.PENDING
                and _is_stale_pending_task(stale_pending_task, now)
            ):
                logger.warning(
                    "Failing stale pending issuance task before reissue: nest_id=%s, doc_type=%s, task_id=%s, created_at=%s",
                    nest_id,
                    doc_type,
                    stale_pending_task.id,
                    stale_pending_task.created_at,
                )
                stale_pending_task.status = TaskStatusEnum.FAILED
                stale_pending_task.error_code = IssuanceErrorCodeEnum.STALE_PENDING
            elif stale_pending_task.status == TaskStatusEnum.PENDING:
                if _maybe_upgrade_to_manual(stale_pending_task, triggered_by):
                    await db.commit()
                logger.info(
                    "Reusing pending issuance task after stale recheck: nest_id=%s, doc_type=%s, task_id=%s",
                    nest_id,
                    doc_type,
                    stale_pending_task.id,
                )
                return stale_pending_task

    issuance_task = IssuanceTask(
        nest_id=nest_id,
        document_type=doc_type,
        status=TaskStatusEnum.PENDING,
        triggered_by=triggered_by,
    )
    db.add(issuance_task)
    await db.commit()
    await db.refresh(issuance_task)

    try:
        celery_result = celery_app.send_task(
            ISSUANCE_TASK_NAMES[doc_type],
            args=[str(issuance_task.id)],
        )
    except Exception as exc:
        issuance_task.status = TaskStatusEnum.FAILED
        issuance_task.error_code = IssuanceErrorCodeEnum.DISPATCH_FAILED
        await db.commit()
        logger.exception(
            "Issuance dispatch failed: issuance_task_id=%s, doc_type=%s",
            issuance_task.id,
            doc_type,
        )
        raise InternalServerErrorException("발급 작업 생성에 실패했습니다.") from exc

    issuance_task.celery_task_id = celery_result.id
    await db.commit()
    await db.refresh(issuance_task)

    logger.info(
        "Issuance task created: issuance_task_id=%s, doc_type=%s, celery_task_id=%s",
        issuance_task.id,
        doc_type,
        celery_result.id,
    )
    return issuance_task


async def get_issuance_status(
    db: AsyncSession,
    nest_id: uuid.UUID,
    task_id: uuid.UUID,
    user_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
) -> IssuanceTask:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): 발급 대상 둥지 ID
        - task_id (uuid.UUID): 조회할 발급 작업 ID
        - user_id (uuid.UUID): 조회 요청 사용자 ID
        - doc_type (DocumentTypeEnum): 조회할 문서 종류

    Output:
        - IssuanceTask: 조회된 발급 작업 레코드

    Exception:
        - IssuanceTaskNotFoundException(404): task_id가 없거나 nest/doc_type과 일치하지 않는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - `task_id`, `nest_id`, `doc_type`이 모두 일치하는 발급 작업을 조회합니다.
        - 작업 존재 확인 후 둥지 소유 권한을 다시 검증해 다른 사용자의 상태 조회를 차단합니다.
    """
    result = await db.execute(
        select(IssuanceTask).where(
            IssuanceTask.id == task_id,
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == doc_type,
        )
    )
    issuance_task = result.scalar_one_or_none()

    if not issuance_task:
        raise IssuanceTaskNotFoundException()

    nest = await db.get(Nest, nest_id)
    if not nest or nest.user_id != user_id:
        raise NestPermissionException()

    return issuance_task


async def get_ocr_status(
    db: AsyncSession,
    nest_id: uuid.UUID,
    task_id: uuid.UUID,
    user_id: uuid.UUID,
) -> OcrTask:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): OCR 대상 둥지 ID
        - task_id (uuid.UUID): 조회할 OCR 작업 ID
        - user_id (uuid.UUID): 조회 요청 사용자 ID

    Output:
        - OcrTask: 조회된 OCR 작업 레코드

    Exception:
        - OcrTaskNotFoundException(404): task_id가 없거나 nest_id와 일치하지 않는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - `task_id`, `nest_id`가 일치하는 OCR 작업을 조회합니다.
        - 작업 존재 확인 후 둥지 소유 권한을 검증해 다른 사용자의 상태 조회를 차단합니다.
    """
    result = await db.execute(
        select(OcrTask).where(
            OcrTask.id == task_id,
            OcrTask.nest_id == nest_id,
        )
    )
    ocr_task = result.scalar_one_or_none()

    if not ocr_task:
        raise OcrTaskNotFoundException()

    nest = await db.get(Nest, nest_id)
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    return ocr_task
