import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_app import celery_app
from app.core.exceptions import InternalServerErrorException
from app.domains.checklist.exceptions import (
    ActiveRegistryIssuanceExistsException,
    IssuanceTaskNotFoundException,
    OcrTaskNotFoundException,
)
from app.models.analysis import File
from app.models.ocr import OcrTask
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.enums import (
    DocumentTypeEnum,
    FileRoleEnum,
    IssuanceErrorCodeEnum,
    IssuanceTriggeredByEnum,
    RegistryChangeStatusEnum,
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


def _mark_visible_to_user(
    task: IssuanceTask,
    *,
    requested_by_user: bool,
    now: datetime,
) -> bool:
    """
    Input:
        - task (IssuanceTask): 재사용할 발급 작업 레코드
        - requested_by_user (bool): 현재 요청이 사용자 명시 발급 요청이면 True
        - now (datetime): visible_to_user_at에 기록할 UTC 기준 시각

    Output:
        - bool: visible_to_user_at이 새로 기록되었으면 True

    Exception:
        - 없음

    Description:
        - 사용자 명시 요청이 기존 AUTO/MANUAL task를 재사용할 때 UI 노출 가능 시점을 기록합니다.
        - triggered_by는 발급 출처이므로 AUTO task를 재사용해도 MANUAL로 바꾸지 않습니다.
        - commit은 호출부에서 책임집니다.
    """
    if requested_by_user and task.visible_to_user_at is None:
        task.visible_to_user_at = now
        return True
    return False


async def _get_latest_document_file(
    db: AsyncSession,
    nest_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
) -> File | None:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): 파일을 조회할 둥지 ID
        - doc_type (DocumentTypeEnum): 조회할 문서 종류

    Output:
        - File | None: 해당 둥지/문서 유형의 최신 S3 파일 레코드. 없으면 None

    Exception:
        - 없음

    Description:
        - 발급 task의 file_id 연결이 누락된 과거 데이터 보정에 사용합니다.
        - 사용자가 건축물대장 발급을 요청했을 때 기존 파일이 있으면 새 발급을 dispatch하지 않고 파일을 채택합니다.
    """
    conditions = [
        File.nest_id == nest_id,
        File.document_type == doc_type,
        File.s3_url.is_not(None),
    ]
    if doc_type == DocumentTypeEnum.LEDGER:
        conditions.append(File.file_role == FileRoleEnum.PRIMARY)

    result = await db.execute(
        select(File)
        .where(*conditions)
        .order_by(File.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def request_issuance(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
    triggered_by: IssuanceTriggeredByEnum = IssuanceTriggeredByEnum.AUTO,
    force: bool = False,
) -> IssuanceTask:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): 발급 대상 둥지 ID
        - user_id (uuid.UUID): 발급 요청 사용자 ID
        - doc_type (DocumentTypeEnum): 발급할 문서 종류
        - triggered_by (IssuanceTriggeredByEnum): 자동(둥지 생성) 또는 수동(사용자 요청) 발급 구분
        - force (bool): True이면 LEDGER SUCCESS 캐시 재사용을 건너뛰고 새 task를 생성합니다.
          사용자가 "이미 파일이 있는데도 새로 떼겠다"고 확인 모달을 통과한 경우에 사용합니다.
          PROCESSING/PENDING 재사용은 force 여부와 무관하게 유지됩니다(중복 dispatch 방지).

    Output:
        - IssuanceTask: 새로 생성했거나 재사용한 발급 작업 레코드

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        - InternalServerErrorException(500): Celery 작업 dispatch에 실패한 경우

    Description:
        - 둥지 존재 여부와 소유 권한을 먼저 검증합니다.
        - 건축물대장(LEDGER)은 force=False일 때만 SUCCESS 작업 또는 기존 파일을 재사용합니다.
          수동 요청이 재사용하면 triggered_by는 유지하고 visible_to_user_at만 기록합니다.
        - PROCESSING 작업이 있으면 해당 작업을 재사용합니다.
        - PENDING 작업이 있으면 stale 여부를 다시 확인해 재사용하거나 FAILED로 마감합니다.
        - 진행 중인 작업(PENDING/PROCESSING)을 수동 요청이 재사용하면 visible_to_user_at을 기록합니다.
        - 재사용 가능한 작업이 없으면 새 `IssuanceTask`를 생성하고 Celery 발급 작업을 dispatch합니다.
    """
    requested_by_user = triggered_by == IssuanceTriggeredByEnum.MANUAL
    now = datetime.now(timezone.utc)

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
    # force=True면 사용자가 확인 모달을 통과해 명시적으로 새 발급을 요청한 경우이므로 캐시를 건너뜀
    if doc_type == DocumentTypeEnum.LEDGER and not force:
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
        latest_file: File | None = None
        if success_task is not None:
            should_commit = False
            if success_task.file_id is None:
                latest_file = await _get_latest_document_file(db, nest_id, doc_type)
                if latest_file is not None:
                    success_task.file_id = latest_file.id
                    should_commit = True

            if success_task.file_id is not None and _mark_visible_to_user(
                success_task,
                requested_by_user=requested_by_user,
                now=now,
            ):
                should_commit = True

            if success_task.file_id is not None:
                if should_commit:
                    await db.commit()
                    await db.refresh(success_task)
                logger.info(
                    "Reusing successful issuance task: nest_id=%s, doc_type=%s, task_id=%s",
                    nest_id,
                    doc_type,
                    success_task.id,
                )
                return success_task

        if requested_by_user:
            if latest_file is None:
                latest_file = await _get_latest_document_file(db, nest_id, doc_type)
            if latest_file is not None:
                # 과거 데이터에서 task-file 연결이 누락됐더라도 사용자가 요청하면 파일을 채택해 노출한다.
                issuance_task = IssuanceTask(
                    nest_id=nest_id,
                    document_type=doc_type,
                    status=TaskStatusEnum.SUCCESS,
                    triggered_by=triggered_by,
                    file_id=latest_file.id,
                    visible_to_user_at=now,
                )
                db.add(issuance_task)
                await db.commit()
                await db.refresh(issuance_task)
                logger.info(
                    "Adopted existing ledger file for issuance task: nest_id=%s, file_id=%s, task_id=%s",
                    nest_id,
                    latest_file.id,
                    issuance_task.id,
                )
                return issuance_task

    active_task_result = await db.execute(
        select(IssuanceTask)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == doc_type,
            (
                IssuanceTask.status.in_(
                    (TaskStatusEnum.PROCESSING, TaskStatusEnum.PENDING)
                )
                | (
                    (IssuanceTask.status == TaskStatusEnum.SUCCESS)
                    & IssuanceTask.source_status_id.is_not(None)
                    & (IssuanceTask.change_status == RegistryChangeStatusEnum.PENDING)
                )
            ),
        )
        .order_by(
            case(
                (IssuanceTask.status == TaskStatusEnum.PROCESSING, 0),
                (IssuanceTask.status == TaskStatusEnum.PENDING, 1),
                else_=2,
            ),
            IssuanceTask.created_at.desc(),
        )
    )
    active_task = None
    for candidate in active_task_result.scalars().all():
        if (
            candidate.status == TaskStatusEnum.SUCCESS
            and candidate.source_status_id is not None
            and candidate.change_status == RegistryChangeStatusEnum.PENDING
            and candidate.file_id is not None
        ):
            latest_ocr_task = await db.scalar(
                select(OcrTask)
                .where(OcrTask.file_id == candidate.file_id)
                .order_by(OcrTask.created_at.desc())
                .limit(1)
            )
            if (
                latest_ocr_task is not None
                and latest_ocr_task.status == TaskStatusEnum.FAILED
            ):
                continue
        active_task = candidate
        break

    if active_task is not None:
        if (
            doc_type == DocumentTypeEnum.REGISTRY
            and active_task.source_status_id is not None
            and active_task.change_status is not None
        ):
            raise ActiveRegistryIssuanceExistsException()

        if active_task.status == TaskStatusEnum.PROCESSING:
            if _mark_visible_to_user(
                active_task,
                requested_by_user=requested_by_user,
                now=now,
            ):
                await db.commit()
                await db.refresh(active_task)
            logger.info(
                "Reusing processing issuance task: nest_id=%s, doc_type=%s, task_id=%s",
                nest_id,
                doc_type,
                active_task.id,
            )
            return active_task

        if not _is_stale_pending_task(active_task, now):
            if _mark_visible_to_user(
                active_task,
                requested_by_user=requested_by_user,
                now=now,
            ):
                await db.commit()
                await db.refresh(active_task)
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
                if _mark_visible_to_user(
                    stale_pending_task,
                    requested_by_user=requested_by_user,
                    now=now,
                ):
                    await db.commit()
                    await db.refresh(stale_pending_task)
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

    issuance_task = IssuanceTask(
        nest_id=nest_id,
        document_type=doc_type,
        status=TaskStatusEnum.PENDING,
        triggered_by=triggered_by,
        visible_to_user_at=now if requested_by_user else None,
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
