import logging
import uuid

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_app import celery_app
from app.core.exceptions import InternalServerErrorException
from app.domains.checklist.exceptions import (
    ActiveRegistryIssuanceExistsException,
    RegistryReissueNotReadyException,
)
from app.domains.checklist.factory.item_keys import (
    REGISTRY_FINAL_ANALYZE,
    REGISTRY_FINAL_ISSUE,
    REGISTRY_REANALYZE,
    REGISTRY_REISSUE,
)
from app.domains.checklist.schemas import RegistryReissueReadinessData
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File, LLMReport
from app.models.checklist import ChecklistStatus
from app.models.enums import (
    DocumentTypeEnum,
    IssuanceErrorCodeEnum,
    IssuanceTriggeredByEnum,
    RegistryChangeStatusEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest

logger = logging.getLogger("checklist.reissue.service")

REGISTRY_REISSUE_TASK_NAME = "issuance.issue_registry_task"
ACTIVE_STATUSES = (TaskStatusEnum.PENDING, TaskStatusEnum.PROCESSING)
SOURCE_TARGET_ITEM_KEY_MAP = {
    REGISTRY_REISSUE: REGISTRY_REANALYZE,
    REGISTRY_FINAL_ISSUE: REGISTRY_FINAL_ANALYZE,
}


def _is_reissue_task(task: IssuanceTask) -> bool:
    return (
        task.document_type == DocumentTypeEnum.REGISTRY
        and task.source_status_id is not None
        and task.change_status is not None
    )


def _target_item_key(source_item_key: str) -> str:
    return SOURCE_TARGET_ITEM_KEY_MAP[source_item_key]


async def _ensure_nest_owner(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Nest:
    stmt = select(Nest).where(Nest.id == nest_id)
    if for_update:
        stmt = stmt.with_for_update()

    result = await db.execute(stmt)
    nest = result.scalar_one_or_none()
    if nest is None:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()
    return nest


async def _get_source_status(
    db: AsyncSession,
    nest_id: uuid.UUID,
    source_status_id: uuid.UUID,
) -> ChecklistStatus | None:
    result = await db.execute(
        select(ChecklistStatus).where(
            ChecklistStatus.id == source_status_id,
            ChecklistStatus.nest_id == nest_id,
        )
    )
    return result.scalar_one_or_none()


async def _get_latest_visible_registry_task(
    db: AsyncSession,
    nest_id: uuid.UUID,
) -> IssuanceTask | None:
    result = await db.execute(
        select(IssuanceTask)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == DocumentTypeEnum.REGISTRY,
            IssuanceTask.status == TaskStatusEnum.SUCCESS,
            IssuanceTask.file_id.is_not(None),
            IssuanceTask.visible_to_user_at.is_not(None),
        )
        .order_by(
            IssuanceTask.issued_at.desc().nullslast(),
            IssuanceTask.visible_to_user_at.desc(),
            IssuanceTask.created_at.desc(),
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _get_latest_report_for_file(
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


async def _get_active_registry_task(
    db: AsyncSession,
    nest_id: uuid.UUID,
) -> IssuanceTask | None:
    result = await db.execute(
        select(IssuanceTask)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == DocumentTypeEnum.REGISTRY,
            IssuanceTask.status.in_(ACTIVE_STATUSES),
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
    return result.scalar_one_or_none()


async def get_registry_reissue_readiness(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID,
) -> RegistryReissueReadinessData:
    await _ensure_nest_owner(db, nest_id, user_id)

    source_status = await _get_source_status(db, nest_id, source_status_id)
    if source_status is None:
        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="SOURCE_STATUS_NOT_FOUND",
            source_status_id=source_status_id,
        )

    if source_status.item_key not in SOURCE_TARGET_ITEM_KEY_MAP:
        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="SOURCE_STATUS_NOT_ALLOWED",
            source_status_id=source_status.id,
            source_item_key=source_status.item_key,
        )

    active_task = await _get_active_registry_task(db, nest_id)
    if active_task is not None:
        if (
            _is_reissue_task(active_task)
            and active_task.source_status_id == source_status.id
        ):
            return RegistryReissueReadinessData(
                can_reissue=True,
                reason="READY",
                source_status_id=source_status.id,
                source_item_key=source_status.item_key,
                target_item_key=_target_item_key(source_status.item_key),
                active_task_id=active_task.id,
            )

        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="ACTIVE_REGISTRY_ISSUANCE_EXISTS",
            source_status_id=source_status.id,
            source_item_key=source_status.item_key,
            target_item_key=_target_item_key(source_status.item_key),
            active_task_id=active_task.id,
        )

    previous_task = await _get_latest_visible_registry_task(db, nest_id)
    if previous_task is None or previous_task.file_id is None:
        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="NO_REGISTRY_FILE",
            source_status_id=source_status.id,
            source_item_key=source_status.item_key,
            target_item_key=_target_item_key(source_status.item_key),
        )

    previous_file = await db.get(File, previous_task.file_id)
    if previous_file is None or not previous_file.ocr_text:
        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="OCR_NOT_READY",
            previous_file_id=previous_task.file_id,
            source_status_id=source_status.id,
            source_item_key=source_status.item_key,
            target_item_key=_target_item_key(source_status.item_key),
        )

    previous_report = await _get_latest_report_for_file(db, nest_id, previous_file.id)
    if previous_report is None:
        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="NO_PREVIOUS_REPORT",
            previous_file_id=previous_file.id,
            source_status_id=source_status.id,
            source_item_key=source_status.item_key,
            target_item_key=_target_item_key(source_status.item_key),
        )

    return RegistryReissueReadinessData(
        can_reissue=True,
        reason="READY",
        previous_file_id=previous_file.id,
        previous_report_id=previous_report.id,
        source_status_id=source_status.id,
        source_item_key=source_status.item_key,
        target_item_key=_target_item_key(source_status.item_key),
    )


def _raise_not_ready(readiness: RegistryReissueReadinessData) -> None:
    if readiness.reason == "ACTIVE_REGISTRY_ISSUANCE_EXISTS":
        raise ActiveRegistryIssuanceExistsException()
    raise RegistryReissueNotReadyException()


async def request_registry_reissue(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID,
) -> IssuanceTask:
    await _ensure_nest_owner(db, nest_id, user_id, for_update=True)

    readiness = await get_registry_reissue_readiness(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        source_status_id=source_status_id,
    )
    if not readiness.can_reissue:
        _raise_not_ready(readiness)

    if readiness.active_task_id is not None:
        result = await db.execute(
            select(IssuanceTask).where(IssuanceTask.id == readiness.active_task_id)
        )
        active_task = result.scalar_one_or_none()
        if active_task is None:
            raise RegistryReissueNotReadyException()
        return active_task

    if (
        readiness.previous_file_id is None
        or readiness.previous_report_id is None
        or readiness.source_item_key is None
    ):
        raise RegistryReissueNotReadyException()

    issuance_task = IssuanceTask(
        nest_id=nest_id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.PENDING,
        triggered_by=IssuanceTriggeredByEnum.MANUAL,
        previous_file_id=readiness.previous_file_id,
        previous_report_id=readiness.previous_report_id,
        source_status_id=source_status_id,
        source_item_key=readiness.source_item_key,
        change_status=RegistryChangeStatusEnum.PENDING,
    )
    db.add(issuance_task)
    await db.commit()
    await db.refresh(issuance_task)

    try:
        celery_result = celery_app.send_task(
            REGISTRY_REISSUE_TASK_NAME,
            args=[str(issuance_task.id)],
        )
    except Exception as exc:
        issuance_task.status = TaskStatusEnum.FAILED
        issuance_task.error_code = IssuanceErrorCodeEnum.DISPATCH_FAILED
        await db.commit()
        logger.exception(
            "Registry reissue dispatch failed: issuance_task_id=%s",
            issuance_task.id,
        )
        raise InternalServerErrorException("발급 작업 생성에 실패했습니다.") from exc

    issuance_task.celery_task_id = celery_result.id
    await db.commit()
    await db.refresh(issuance_task)

    logger.info(
        "Registry reissue task created: issuance_task_id=%s, source_status_id=%s",
        issuance_task.id,
        source_status_id,
    )
    return issuance_task
