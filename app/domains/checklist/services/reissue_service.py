import logging
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import s3
from app.core.celery_app import celery_app
from app.core.exceptions import InternalServerErrorException
from app.domains.checklist.exceptions import (
    ActiveRegistryIssuanceExistsException,
    IssuanceTaskNotFoundException,
    RegistryReissueNotReadyException,
)
from app.domains.checklist.factory.pipeline import PREREQUISITE_MAP
from app.domains.checklist.factory.item_keys import (
    REGISTRY_FINAL_ANALYZE,
    REGISTRY_FINAL_ISSUE,
    REGISTRY_REANALYZE,
    REGISTRY_REISSUE,
)
from app.domains.checklist.schemas import RegistryReissueReadinessData
from app.domains.checklist.services.manual_upload_service import (
    _best_effort_delete,
    _verify_s3_key_ownership,
    _verify_uploaded_object,
    create_manual_upload_url,
)
from app.domains.checklist.services.ocr_service import request_ocr
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File, LLMReport
from app.models.checklist import ChecklistStatus
from app.models.enums import (
    DocumentTypeEnum,
    ChecklistStatusEnum,
    IssuanceErrorCodeEnum,
    IssuanceTriggeredByEnum,
    RegistryChangeStatusEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest
from app.models.ocr import OcrTask

logger = logging.getLogger("checklist.reissue.service")

REGISTRY_REISSUE_TASK_NAME = "issuance.issue_registry_task"
ACTIVE_STATUSES = (TaskStatusEnum.PENDING, TaskStatusEnum.PROCESSING)
SOURCE_TARGET_ITEM_KEY_MAP = {
    REGISTRY_REISSUE: REGISTRY_REANALYZE,
    REGISTRY_FINAL_ISSUE: REGISTRY_FINAL_ANALYZE,
}
TARGET_SOURCE_ITEM_KEY_MAP = {
    target_item_key: source_item_key
    for source_item_key, target_item_key in SOURCE_TARGET_ITEM_KEY_MAP.items()
}


def _is_reissue_task(task: IssuanceTask) -> bool:
    return (
        task.document_type == DocumentTypeEnum.REGISTRY
        and task.source_status_id is not None
        and task.change_status is not None
    )


def _is_pending_change_reissue_task(task: IssuanceTask) -> bool:
    return (
        _is_reissue_task(task)
        and task.status == TaskStatusEnum.SUCCESS
        and task.change_status == RegistryChangeStatusEnum.PENDING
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


async def _get_latest_visible_registry_task_with_report(
    db: AsyncSession,
    nest_id: uuid.UUID,
) -> tuple[IssuanceTask, File, LLMReport] | None:
    result = await db.execute(
        select(IssuanceTask, File, LLMReport)
        .join(File, File.id == IssuanceTask.file_id)
        .join(LLMReport, LLMReport.file_id == File.id)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == DocumentTypeEnum.REGISTRY,
            IssuanceTask.status == TaskStatusEnum.SUCCESS,
            IssuanceTask.file_id.is_not(None),
            IssuanceTask.visible_to_user_at.is_not(None),
            LLMReport.nest_id == nest_id,
        )
        .order_by(
            IssuanceTask.issued_at.desc().nullslast(),
            IssuanceTask.visible_to_user_at.desc(),
            LLMReport.created_at.desc(),
            IssuanceTask.created_at.desc(),
        )
        .limit(1)
    )
    return result.one_or_none()


async def _get_active_registry_task(
    db: AsyncSession,
    nest_id: uuid.UUID,
    source_status_id: uuid.UUID,
) -> IssuanceTask | None:
    result = await db.execute(
        select(IssuanceTask)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == DocumentTypeEnum.REGISTRY,
            (
                IssuanceTask.status.in_(ACTIVE_STATUSES)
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
    candidates = result.scalars().all()
    for task in candidates:
        if _is_pending_change_reissue_task(task) and task.file_id is not None:
            latest_ocr_task = await _get_latest_ocr_task(db, task.file_id)
            if (
                latest_ocr_task is not None
                and latest_ocr_task.status == TaskStatusEnum.FAILED
            ):
                continue

        if (
            _is_pending_change_reissue_task(task)
            and task.source_status_id != source_status_id
        ):
            continue

        return task
    return None


async def _get_latest_ocr_task(
    db: AsyncSession,
    file_id: uuid.UUID,
) -> OcrTask | None:
    result = await db.execute(
        select(OcrTask)
        .where(OcrTask.file_id == file_id)
        .order_by(OcrTask.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _normalize_ocr_text(value: object) -> str:
    if value is None:
        return ""

    text = str(value)
    text = re.sub(r"<\s*br\s*/?\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(
        r"<\s*del\s*>(.*?)<\s*/\s*del\s*>",
        r"[deleted]\1[/deleted]",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(
        r"<\s*sup\s*>\s*2\s*<\s*/\s*sup\s*>",
        "2",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\\(?:mathrm|text)\s*\{\s*m\s*\}", "m", text)
    text = re.sub(r"\\[,\s]+", " ", text)
    text = re.sub(r"[{}]", "", text)
    text = re.sub(r"\^\s*2", "2", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u33a1", "m2").replace("m\u00b2", "m2")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?<=\d)\s+(?=m2\b)", "", text, flags=re.IGNORECASE)
    return text.strip()


def _canonicalize_ocr_cell(value: object) -> tuple:
    if isinstance(value, dict):
        return (
            _normalize_ocr_text(value.get("text_active")),
            _normalize_ocr_text(value.get("text_canceled")),
            bool(value.get("canceled")),
        )
    return (_normalize_ocr_text(value), "", False)


def _canonicalize_registry_ocr(ocr_text: object) -> tuple:
    if not isinstance(ocr_text, dict):
        return (("raw", _normalize_ocr_text(ocr_text)),)

    sections = ocr_text.get("sections")
    if not isinstance(sections, list):
        return (("raw", _normalize_ocr_text(ocr_text)),)

    canonical_sections: list[tuple] = []
    section_counts: dict[str, int] = {}

    for section in sections:
        if not isinstance(section, dict):
            canonical_sections.append(
                ("unknown", 0, (("raw", _normalize_ocr_text(section)),))
            )
            continue

        section_meta = section.get("section")
        if isinstance(section_meta, dict):
            section_name = _normalize_ocr_text(section_meta.get("name"))
        else:
            section_name = _normalize_ocr_text(section_meta)
        section_index = section_counts.get(section_name, 0)
        section_counts[section_name] = section_index + 1

        rows = section.get("rows")
        canonical_rows: list[tuple] = []
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    canonical_rows.append((None, (("raw", _normalize_ocr_text(row)),)))
                    continue

                data = row.get("data")
                cells: list[tuple] = []
                if isinstance(data, dict):
                    cells = [
                        (key, _canonicalize_ocr_cell(data[key]))
                        for key in sorted(data.keys())
                    ]

                canonical_rows.append((row.get("row_status"), tuple(cells)))

        canonical_sections.append((section_name, section_index, tuple(canonical_rows)))

    return tuple(canonical_sections)


def _has_registry_ocr_changed(
    previous_ocr_text: object,
    current_ocr_text: object,
) -> bool:
    return _canonicalize_registry_ocr(previous_ocr_text) != _canonicalize_registry_ocr(
        current_ocr_text
    )


async def _mark_checklist_success(
    db: AsyncSession,
    nest_id: uuid.UUID,
    status_id: uuid.UUID,
) -> None:
    checklist_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.id == status_id,
            ChecklistStatus.nest_id == nest_id,
        )
    )
    if checklist_status is None:
        raise RegistryReissueNotReadyException()

    checklist_status.status = ChecklistStatusEnum.SUCCESS
    toggled_key = checklist_status.item_key
    dependent_keys = [
        key for key, prereqs in PREREQUISITE_MAP.items() if toggled_key in prereqs
    ]
    if not dependent_keys:
        return

    dependents = (
        await db.scalars(
            select(ChecklistStatus).where(
                ChecklistStatus.nest_id == nest_id,
                ChecklistStatus.item_key.in_(dependent_keys),
            )
        )
    ).all()

    for dependent in dependents:
        if dependent.status != ChecklistStatusEnum.LOCKED:
            continue

        other_prereqs = [
            prereq
            for prereq in PREREQUISITE_MAP[dependent.item_key]
            if prereq != toggled_key
        ]
        if not other_prereqs:
            dependent.status = ChecklistStatusEnum.TODO
            continue

        other_statuses = (
            await db.scalars(
                select(ChecklistStatus).where(
                    ChecklistStatus.nest_id == nest_id,
                    ChecklistStatus.item_key.in_(other_prereqs),
                )
            )
        ).all()
        if all(
            status.status == ChecklistStatusEnum.SUCCESS for status in other_statuses
        ):
            dependent.status = ChecklistStatusEnum.TODO


async def _maybe_compare_registry_reissue(
    db: AsyncSession,
    task_id: uuid.UUID,
) -> None:
    result = await db.execute(
        select(IssuanceTask).where(IssuanceTask.id == task_id).with_for_update()
    )
    task = result.scalar_one_or_none()
    if task is None or not _is_reissue_task(task):
        return

    if (
        task.status != TaskStatusEnum.SUCCESS
        or task.file_id is None
        or task.previous_file_id is None
        or task.source_status_id is None
        or task.change_status != RegistryChangeStatusEnum.PENDING
    ):
        return

    current_ocr_task = await _get_latest_ocr_task(db, task.file_id)
    if current_ocr_task is None or current_ocr_task.status != TaskStatusEnum.SUCCESS:
        return

    previous_file = await db.get(File, task.previous_file_id)
    current_file = await db.get(File, task.file_id)
    if (
        previous_file is None
        or current_file is None
        or not previous_file.ocr_text
        or not current_file.ocr_text
    ):
        return

    try:
        has_changed = _has_registry_ocr_changed(
            previous_file.ocr_text,
            current_file.ocr_text,
        )
    except Exception:
        logger.exception("Registry reissue OCR compare failed: task_id=%s", task.id)
        task.change_status = RegistryChangeStatusEnum.FAILED
        task.change_checked_at = datetime.now(timezone.utc)
        await db.commit()
        return

    task.change_status = (
        RegistryChangeStatusEnum.CHANGED
        if has_changed
        else RegistryChangeStatusEnum.UNCHANGED
    )
    task.change_checked_at = datetime.now(timezone.utc)

    try:
        # 발급 상태 조회 시 처리되지만, 분석 상태 조회만 하는 경우에 대비하여 한 번 더 보정
        await _mark_checklist_success(db, task.nest_id, task.source_status_id)
        if not has_changed:
            source_item_key = task.source_item_key
            if (
                source_item_key is None
                or source_item_key not in SOURCE_TARGET_ITEM_KEY_MAP
            ):
                raise RegistryReissueNotReadyException()
            target_status = await db.scalar(
                select(ChecklistStatus).where(
                    ChecklistStatus.nest_id == task.nest_id,
                    ChecklistStatus.item_key
                    == SOURCE_TARGET_ITEM_KEY_MAP[source_item_key],
                )
            )
            if target_status is not None:
                await _mark_checklist_success(db, task.nest_id, target_status.id)
    except Exception:
        logger.exception(
            "Registry reissue compare post-processing failed: task_id=%s",
            task.id,
        )
        task.change_status = RegistryChangeStatusEnum.FAILED
        task.change_checked_at = datetime.now(timezone.utc)
        await db.commit()
        return

    await db.commit()
    await db.refresh(task)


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

    active_task = await _get_active_registry_task(db, nest_id, source_status.id)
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

    baseline = await _get_latest_visible_registry_task_with_report(db, nest_id)
    if baseline is None:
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

        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="NO_PREVIOUS_REPORT",
            previous_file_id=previous_file.id,
            source_status_id=source_status.id,
            source_item_key=source_status.item_key,
            target_item_key=_target_item_key(source_status.item_key),
        )

    _, previous_file, previous_report = baseline
    if not previous_file.ocr_text:
        return RegistryReissueReadinessData(
            can_reissue=False,
            reason="OCR_NOT_READY",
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


async def _get_manual_upload_context(
    db: AsyncSession,
    readiness: RegistryReissueReadinessData,
) -> tuple[uuid.UUID, uuid.UUID, str]:
    if not readiness.can_reissue:
        _raise_not_ready(readiness)

    if readiness.active_task_id is not None:
        result = await db.execute(
            select(IssuanceTask).where(IssuanceTask.id == readiness.active_task_id)
        )
        active_task = result.scalar_one_or_none()
        if active_task is None:
            raise RegistryReissueNotReadyException()

        if not _is_pending_change_reissue_task(active_task):
            _raise_not_ready(readiness)

        if (
            active_task.previous_file_id is None
            or active_task.previous_report_id is None
            or active_task.source_item_key is None
        ):
            raise RegistryReissueNotReadyException()

        return (
            active_task.previous_file_id,
            active_task.previous_report_id,
            active_task.source_item_key,
        )

    if (
        readiness.previous_file_id is None
        or readiness.previous_report_id is None
        or readiness.source_item_key is None
    ):
        raise RegistryReissueNotReadyException()

    return (
        readiness.previous_file_id,
        readiness.previous_report_id,
        readiness.source_item_key,
    )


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

    previous_file_id = readiness.previous_file_id
    previous_report_id = readiness.previous_report_id
    source_item_key = readiness.source_item_key

    if readiness.active_task_id is not None:
        result = await db.execute(
            select(IssuanceTask).where(IssuanceTask.id == readiness.active_task_id)
        )
        active_task = result.scalar_one_or_none()
        if active_task is None:
            raise RegistryReissueNotReadyException()

        if not _is_pending_change_reissue_task(active_task):
            return active_task

        previous_file_id = active_task.previous_file_id
        previous_report_id = active_task.previous_report_id
        source_item_key = active_task.source_item_key

    if (
        previous_file_id is None
        or previous_report_id is None
        or source_item_key is None
    ):
        raise RegistryReissueNotReadyException()

    issuance_task = IssuanceTask(
        nest_id=nest_id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.PENDING,
        triggered_by=IssuanceTriggeredByEnum.MANUAL,
        previous_file_id=previous_file_id,
        previous_report_id=previous_report_id,
        source_status_id=source_status_id,
        source_item_key=source_item_key,
        change_status=RegistryChangeStatusEnum.PENDING,
        visible_to_user_at=datetime.now(timezone.utc),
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


async def create_registry_reissue_manual_upload_url(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID,
) -> tuple[str, str]:
    await _ensure_nest_owner(db, nest_id, user_id)

    readiness = await get_registry_reissue_readiness(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        source_status_id=source_status_id,
    )
    await _get_manual_upload_context(db, readiness)

    return await create_manual_upload_url(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        doc_type=DocumentTypeEnum.REGISTRY,
    )


async def complete_registry_reissue_manual_upload(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID,
    s3_key: str,
) -> IssuanceTask:
    await _ensure_nest_owner(db, nest_id, user_id, for_update=True)

    readiness = await get_registry_reissue_readiness(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        source_status_id=source_status_id,
    )
    (
        previous_file_id,
        previous_report_id,
        source_item_key,
    ) = await _get_manual_upload_context(db, readiness)

    _verify_s3_key_ownership(
        s3_key,
        user_id,
        nest_id,
        DocumentTypeEnum.REGISTRY,
    )

    try:
        _verify_uploaded_object(s3_key)
    except Exception:
        _best_effort_delete(s3_key, reason="reissue manual upload verification failed")
        raise

    try:
        s3.set_content_disposition_attachment(
            s3_key,
            filename=f"{DocumentTypeEnum.REGISTRY.value.lower()}.pdf",
        )
    except Exception:
        _best_effort_delete(
            s3_key,
            reason="reissue manual upload content-disposition update failed",
        )
        raise

    try:
        file_record = File(
            nest_id=nest_id,
            document_type=DocumentTypeEnum.REGISTRY,
            s3_url=s3_key,
        )
        db.add(file_record)
        await db.flush()

        now = datetime.now(timezone.utc)
        issuance_task = IssuanceTask(
            nest_id=nest_id,
            document_type=DocumentTypeEnum.REGISTRY,
            status=TaskStatusEnum.SUCCESS,
            triggered_by=IssuanceTriggeredByEnum.MANUAL_UPLOAD,
            file_id=file_record.id,
            visible_to_user_at=now,
            issued_at=now,
            previous_file_id=previous_file_id,
            previous_report_id=previous_report_id,
            source_status_id=source_status_id,
            source_item_key=source_item_key,
            change_status=RegistryChangeStatusEnum.PENDING,
        )
        db.add(issuance_task)
        await db.commit()
        await db.refresh(issuance_task)
    except Exception:
        await db.rollback()
        _best_effort_delete(s3_key, reason="reissue manual upload db commit failed")
        raise

    logger.info(
        "Registry reissue manual upload completed: issuance_task_id=%s, source_status_id=%s, file_id=%s",
        issuance_task.id,
        source_status_id,
        file_record.id,
    )

    try:
        await request_ocr(db, nest_id, file_record.id, user_id)
    except Exception:
        logger.exception(
            "OCR dispatch after registry reissue manual upload failed: file_id=%s",
            file_record.id,
        )

    return issuance_task


async def get_registry_reissue_status(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
) -> tuple[IssuanceTask, OcrTask | None]:
    await _ensure_nest_owner(db, nest_id, user_id)

    result = await db.execute(
        select(IssuanceTask).where(
            IssuanceTask.id == task_id,
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == DocumentTypeEnum.REGISTRY,
        )
    )
    issuance_task = result.scalar_one_or_none()
    if issuance_task is None or not _is_reissue_task(issuance_task):
        raise IssuanceTaskNotFoundException()

    if (
        issuance_task.status == TaskStatusEnum.SUCCESS
        and issuance_task.source_status_id is not None
    ):
        await _mark_checklist_success(
            db,
            issuance_task.nest_id,
            issuance_task.source_status_id,
        )
        await db.commit()
        await db.refresh(issuance_task)

    ocr_task = None
    if issuance_task.file_id is not None:
        ocr_task = await _get_latest_ocr_task(db, issuance_task.file_id)

    return issuance_task, ocr_task


async def get_registry_reissue_analysis_status(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    target_status_id: uuid.UUID,
) -> tuple[IssuanceTask, OcrTask | None]:
    await _ensure_nest_owner(db, nest_id, user_id)

    target_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.id == target_status_id,
            ChecklistStatus.nest_id == nest_id,
        )
    )
    if target_status is None:
        raise RegistryReissueNotReadyException()

    source_item_key = TARGET_SOURCE_ITEM_KEY_MAP.get(target_status.item_key)
    if source_item_key is None:
        raise RegistryReissueNotReadyException()

    result = await db.execute(
        select(IssuanceTask)
        .where(
            IssuanceTask.nest_id == nest_id,
            IssuanceTask.document_type == DocumentTypeEnum.REGISTRY,
            IssuanceTask.source_item_key == source_item_key,
            IssuanceTask.status == TaskStatusEnum.SUCCESS,
            IssuanceTask.file_id.is_not(None),
            IssuanceTask.change_status.is_not(None),
        )
        .order_by(
            IssuanceTask.issued_at.desc().nullslast(),
            IssuanceTask.visible_to_user_at.desc().nullslast(),
            IssuanceTask.created_at.desc(),
        )
        .limit(1)
    )
    issuance_task = result.scalar_one_or_none()
    if issuance_task is None:
        raise RegistryReissueNotReadyException()

    if issuance_task.change_status == RegistryChangeStatusEnum.PENDING:
        await _maybe_compare_registry_reissue(db, issuance_task.id)
        await db.refresh(issuance_task)

    ocr_task = None
    if issuance_task.file_id is not None:
        ocr_task = await _get_latest_ocr_task(db, issuance_task.file_id)

    return issuance_task, ocr_task
