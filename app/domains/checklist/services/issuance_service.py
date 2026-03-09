import uuid
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InternalServerErrorException
from app.models.issuance import IssuanceTask
from app.models.nest import Nest
from app.models.enums import DocumentTypeEnum, TaskStatusEnum, IssuanceErrorCodeEnum
from app.domains.checklist.exceptions import (
    NestNotFoundException,
    NestPermissionException,
    IssuanceTaskNotFoundException,
)

logger = logging.getLogger(__name__)
ACTIVE_ISSUANCE_TASK_STATUSES = (
    TaskStatusEnum.PENDING,
    TaskStatusEnum.PROCESSING,
)


async def request_issuance(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID | None,
    doc_type: DocumentTypeEnum,
) -> IssuanceTask:
    """
    발급 태스크를 생성하고 Celery 태스크를 dispatch합니다.

    Input:
        db (AsyncSession): 비동기 데이터베이스 세션
        nest_id (UUID): 발급 대상 둥지 ID
        user_id (UUID | None): 요청 사용자 ID. None이면 소유권 검증 skip (JWT 미구현 시 임시)
        doc_type (DocumentTypeEnum): 문서 종류 (REGISTRY | LEDGER)

    Output:
        IssuanceTask: 생성된 발급 태스크 레코드

    Exception:
        NestNotFoundException: 해당 nest_id의 둥지가 없을 경우
        NestPermissionException: 해당 둥지가 요청 사용자의 것이 아닐 경우

    Description:
        - IssuanceTask(PENDING) 레코드를 생성하고 Celery 태스크를 dispatch합니다.
        - celery_task_id는 dispatch 후 저장합니다.
        - 태스크 import는 순환 참조 방지를 위해 지연 import합니다.
    """
    # 둥지 존재 확인 + 소유권 검증
    nest_result = await db.execute(
        select(Nest).where(Nest.id == nest_id).with_for_update()
    )
    nest = nest_result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    # TODO: JWT 인증 구현 후 user_id=None 분기 제거 — 항상 소유권 검증
    if user_id is not None and nest.user_id != user_id:
        raise NestPermissionException()

    # IssuanceTask 레코드 생성 후 먼저 commit해서 워커가 항상 조회 가능하게 합니다.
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
        # Celery 태스크 dispatch (순환 참조 방지를 위해 지연 import)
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
            "발급 태스크 dispatch 실패: issuance_task_id=%s, doc_type=%s",
            issuance_task.id,
            doc_type,
        )
        raise InternalServerErrorException("발급 태스크 생성에 실패했습니다.") from exc

    issuance_task.celery_task_id = celery_result.id
    await db.commit()
    await db.refresh(issuance_task)

    logger.info(
        "발급 태스크 생성: issuance_task_id=%s, doc_type=%s, celery_task_id=%s",
        issuance_task.id,
        doc_type,
        celery_result.id,
    )
    return issuance_task


async def get_issuance_status(
    db: AsyncSession,
    nest_id: uuid.UUID,
    task_id: uuid.UUID,
    user_id: uuid.UUID | None,
    doc_type: DocumentTypeEnum,
) -> IssuanceTask:
    """
    발급 태스크의 현재 상태를 조회합니다.

    Input:
        db (AsyncSession): 비동기 데이터베이스 세션
        nest_id (UUID): 둥지 ID (소유권 검증용)
        task_id (UUID): 조회할 IssuanceTask ID
        user_id (UUID | None): 요청 사용자 ID. None이면 소유권 검증 skip (JWT 미구현 시 임시)

    Output:
        IssuanceTask: 조회된 발급 태스크 레코드

    Exception:
        IssuanceTaskNotFoundException: 해당 task_id의 태스크가 없을 경우
        NestPermissionException: 해당 둥지가 요청 사용자의 것이 아닐 경우

    Description:
        - FE 폴링에서 호출됩니다.
        - file_id가 있으면 caller가 pre-signed URL을 생성해서 응답합니다.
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

    # TODO: JWT 인증 구현 후 user_id=None 분기 제거 — 항상 소유권 검증
    if user_id is not None:
        nest = await db.get(Nest, nest_id)
        if not nest or nest.user_id != user_id:
            raise NestPermissionException()

    return issuance_task
