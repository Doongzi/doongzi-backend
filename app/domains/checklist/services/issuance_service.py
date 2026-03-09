import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InternalServerErrorException
from app.domains.checklist.exceptions import (
    IssuanceTaskNotFoundException,
    NestNotFoundException,
    NestPermissionException,
)
from app.models.enums import DocumentTypeEnum, IssuanceErrorCodeEnum, TaskStatusEnum
from app.models.issuance import IssuanceTask
from app.models.nest import Nest

logger = logging.getLogger(__name__)
ACTIVE_ISSUANCE_TASK_STATUSES = (
    TaskStatusEnum.PENDING,
    TaskStatusEnum.PROCESSING,
)


async def request_issuance(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
) -> IssuanceTask:
    """
    Input:
        db (AsyncSession): 비동기 데이터베이스 세션
        nest_id (uuid.UUID): 발급 대상 둥지 ID
        user_id (uuid.UUID): 발급을 요청한 사용자 ID
        doc_type (DocumentTypeEnum): 발급할 문서 종류

    Output:
        IssuanceTask: 생성되었거나 재사용된 발급 태스크 레코드

    Exception:
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        InternalServerErrorException(500): Celery 태스크 dispatch에 실패한 경우

    Description:
        - 둥지 존재 여부와 소유권을 먼저 검증합니다.
        - 동일 둥지/문서 타입에 대해 PENDING 또는 PROCESSING 상태의 활성 태스크가 있으면 재사용합니다.
        - 활성 태스크가 없으면 새 IssuanceTask를 생성하고 Celery 발급 태스크를 dispatch합니다.
    """
    nest_result = await db.execute(
        select(Nest).where(Nest.id == nest_id).with_for_update()
    )
    nest = nest_result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    existing_task_result = await db.execute(
        select(IssuanceTask)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == doc_type,
            IssuanceTask.status.in_(ACTIVE_ISSUANCE_TASK_STATUSES),
        )
        .order_by(IssuanceTask.created_at.desc())
        .limit(1)
    )
    existing_task = existing_task_result.scalar_one_or_none()
    if existing_task is not None:
        logger.info(
            "Reusing active issuance task: nest_id=%s, doc_type=%s, task_id=%s, status=%s",
            nest_id,
            doc_type,
            existing_task.id,
            existing_task.status,
        )
        return existing_task

    issuance_task = IssuanceTask(
        nest_id=nest_id,
        document_type=doc_type,
        status=TaskStatusEnum.PENDING,
    )
    db.add(issuance_task)
    await db.commit()
    await db.refresh(issuance_task)

    try:
        if doc_type == DocumentTypeEnum.REGISTRY:
            from app.domains.checklist.tasks import issue_registry_task

            celery_result = issue_registry_task.delay(str(issuance_task.id))
        else:
            from app.domains.checklist.tasks import issue_ledger_task

            celery_result = issue_ledger_task.delay(str(issuance_task.id))
    except Exception as exc:
        issuance_task.status = TaskStatusEnum.FAILED
        issuance_task.error_code = IssuanceErrorCodeEnum.UNKNOWN
        await db.commit()
        logger.exception(
            "Issuance dispatch failed: issuance_task_id=%s, doc_type=%s",
            issuance_task.id,
            doc_type,
        )
        raise InternalServerErrorException("발급 태스크 생성에 실패했습니다.") from exc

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
        db (AsyncSession): 비동기 데이터베이스 세션
        nest_id (uuid.UUID): 발급 대상 둥지 ID
        task_id (uuid.UUID): 조회할 발급 태스크 ID
        user_id (uuid.UUID): 조회를 요청한 사용자 ID
        doc_type (DocumentTypeEnum): 조회할 문서 종류

    Output:
        IssuanceTask: 조회된 발급 태스크 레코드

    Exception:
        IssuanceTaskNotFoundException(404): task_id가 없거나 nest/doc_type이 일치하지 않는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - task_id, nest_id, 문서 타입이 모두 일치하는 발급 태스크를 조회합니다.
        - 태스크를 찾은 뒤 둥지 소유권을 다시 검증해 다른 사용자의 상태 조회를 차단합니다.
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
