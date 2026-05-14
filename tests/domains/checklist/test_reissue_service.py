from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.factory.item_keys import (
    REGISTRY_FINAL_ISSUE,
    REGISTRY_REANALYZE,
    REGISTRY_REISSUE,
)
from app.domains.checklist.services.reissue_service import (
    _has_registry_ocr_changed,
    _get_manual_upload_context,
    _maybe_compare_registry_reissue,
    get_registry_reissue_analysis_status,
    get_registry_reissue_readiness,
    get_registry_reissue_status,
    request_registry_reissue,
)
from app.models.analysis import File as FileModel, LLMReport
from app.models.checklist import ChecklistStatus
from app.models.enums import (
    ChecklistStatusEnum,
    ContractTypeEnum,
    DocumentTypeEnum,
    IssuanceTriggeredByEnum,
    PropertyTypeEnum,
    ProviderEnum,
    RegistryChangeStatusEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest, PropertyType
from app.models.ocr import OcrTask
from app.models.user import User


def _registry_ocr(*, owner: str = "홍길동", area: str = "84.12㎡") -> dict:
    return {
        "document_id": str(uuid.uuid4()),
        "source_merged_dir": "/tmp/ignore-me",
        "sections": [
            {
                "section": {"name": "표제부"},
                "raw_header_texts": ["ignore this header"],
                "rows": [
                    {
                        "source": "page-1",
                        "row_index": 1,
                        "row_status": "active",
                        "data": {
                            "소유자": {
                                "text_active": owner,
                                "text_canceled": "",
                                "canceled": False,
                            },
                            "면적": {
                                "text_active": area,
                                "text_canceled": "",
                                "canceled": False,
                            },
                        },
                    }
                ],
            }
        ],
    }


async def _create_user(db_session: AsyncSession) -> User:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        email=f"reissue_{suffix}@example.com",
        nickname=f"reissue_{suffix}",
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_nest(db_session: AsyncSession, user_id: uuid.UUID) -> Nest:
    property_type = await db_session.scalar(
        select(PropertyType).where(PropertyType.code == PropertyTypeEnum.APARTMENT)
    )
    if property_type is None:
        property_type = PropertyType(code=PropertyTypeEnum.APARTMENT, name="apartment")
        db_session.add(property_type)
        await db_session.commit()
        await db_session.refresh(property_type)

    nest = Nest(
        user_id=user_id,
        type_id=property_type.id,
        address_road="서울특별시 테스트로 1",
        contract_type=ContractTypeEnum.JEONSE,
        deposit=300000000,
        rent=0,
        name="reissue test nest",
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


async def _create_file(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    ocr_text: dict,
) -> FileModel:
    file_record = FileModel(
        nest_id=nest_id,
        document_type=DocumentTypeEnum.REGISTRY,
        s3_url=f"registry/{nest_id}/{uuid.uuid4()}.pdf",
        ocr_text=ocr_text,
    )
    db_session.add(file_record)
    await db_session.commit()
    await db_session.refresh(file_record)
    return file_record


async def _create_report(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
) -> LLMReport:
    report = LLMReport(
        nest_id=nest_id,
        file_id=file_id,
        output_report={"sections": []},
        summary={"status": "ok"},
        ai_model="test-model",
    )
    db_session.add(report)
    await db_session.commit()
    await db_session.refresh(report)
    return report


async def _create_status(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    item_key: str,
    status: ChecklistStatusEnum,
) -> ChecklistStatus:
    checklist_status = ChecklistStatus(
        nest_id=nest_id,
        item_key=item_key,
        status=status,
    )
    db_session.add(checklist_status)
    await db_session.commit()
    await db_session.refresh(checklist_status)
    return checklist_status


async def _create_visible_registry_task(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
    *,
    issued_at: datetime,
) -> IssuanceTask:
    task = IssuanceTask(
        nest_id=nest_id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.SUCCESS,
        triggered_by=IssuanceTriggeredByEnum.MANUAL_UPLOAD,
        file_id=file_id,
        visible_to_user_at=issued_at,
        issued_at=issued_at,
    )
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)
    return task


async def _create_reissue_task(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    *,
    previous_file_id: uuid.UUID,
    previous_report_id: uuid.UUID | None = None,
    current_file_id: uuid.UUID,
    source_status_id: uuid.UUID,
    source_item_key: str = REGISTRY_REISSUE,
) -> IssuanceTask:
    task = IssuanceTask(
        nest_id=nest_id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.SUCCESS,
        triggered_by=IssuanceTriggeredByEnum.MANUAL_UPLOAD,
        file_id=current_file_id,
        previous_file_id=previous_file_id,
        previous_report_id=previous_report_id,
        source_status_id=source_status_id,
        source_item_key=source_item_key,
        visible_to_user_at=datetime.now(timezone.utc),
        issued_at=datetime.now(timezone.utc),
        change_status=RegistryChangeStatusEnum.PENDING,
    )
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)
    return task


async def _create_success_ocr_task(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
) -> OcrTask:
    task = OcrTask(
        nest_id=nest_id,
        file_id=file_id,
        celery_task_id="ocr-test",
        status=TaskStatusEnum.SUCCESS,
    )
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)
    return task


def test_registry_ocr_compare_ignores_non_semantic_noise() -> None:
    previous = _registry_ocr(area="84.12㎡")
    current = _registry_ocr(area="84.12 m<sup>2</sup>")
    current["sections"][0]["rows"][0]["source"] = "page-99"
    current["sections"][0]["rows"][0]["row_index"] = 99

    assert _has_registry_ocr_changed(previous, current) is False


def test_registry_ocr_compare_detects_cell_change() -> None:
    previous = _registry_ocr(owner="홍길동")
    current = _registry_ocr(owner="김철수")

    assert _has_registry_ocr_changed(previous, current) is True


@pytest.mark.asyncio
@pytest.mark.integration
async def test_reissue_readiness_uses_latest_report_backed_registry_baseline(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    report_backed_file = await _create_file(db_session, nest.id, _registry_ocr())
    report = await _create_report(db_session, nest.id, report_backed_file.id)
    newer_file_without_report = await _create_file(
        db_session,
        nest.id,
        _registry_ocr(owner="源泥좎닔"),
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.TODO,
    )
    now = datetime.now(timezone.utc)
    await _create_visible_registry_task(
        db_session,
        nest.id,
        report_backed_file.id,
        issued_at=now - timedelta(days=1),
    )
    await _create_visible_registry_task(
        db_session,
        nest.id,
        newer_file_without_report.id,
        issued_at=now,
    )

    readiness = await get_registry_reissue_readiness(
        db_session,
        nest.id,
        user.id,
        source_status.id,
    )

    assert readiness.can_reissue is True
    assert readiness.reason == "READY"
    assert readiness.previous_file_id == report_backed_file.id
    assert readiness.previous_report_id == report.id


@pytest.mark.asyncio
@pytest.mark.integration
async def test_reissue_readiness_reuses_success_task_until_change_check_finishes(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    current_file = await _create_file(
        db_session, nest.id, _registry_ocr(owner="源泥좎닔")
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.SUCCESS,
    )
    reissue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
    )

    readiness = await get_registry_reissue_readiness(
        db_session,
        nest.id,
        user.id,
        source_status.id,
    )

    assert readiness.can_reissue is True
    assert readiness.reason == "READY"
    assert readiness.active_task_id == reissue_task.id


@pytest.mark.asyncio
@pytest.mark.integration
async def test_final_issue_readiness_ignores_other_pending_change_task(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    previous_report = await _create_report(db_session, nest.id, previous_file.id)
    await _create_visible_registry_task(
        db_session,
        nest.id,
        previous_file.id,
        issued_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    current_file = await _create_file(
        db_session,
        nest.id,
        _registry_ocr(owner="김철수"),
    )
    reissue_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.SUCCESS,
    )
    await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        previous_report_id=previous_report.id,
        current_file_id=current_file.id,
        source_status_id=reissue_status.id,
    )
    final_issue_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_FINAL_ISSUE,
        ChecklistStatusEnum.TODO,
    )

    readiness = await get_registry_reissue_readiness(
        db_session,
        nest.id,
        user.id,
        final_issue_status.id,
    )

    assert readiness.can_reissue is True
    assert readiness.reason == "READY"
    assert readiness.active_task_id is None
    assert readiness.previous_file_id == previous_file.id
    assert readiness.previous_report_id == previous_report.id
    assert readiness.source_item_key == REGISTRY_FINAL_ISSUE


@pytest.mark.asyncio
@pytest.mark.integration
async def test_reissue_readiness_allows_retry_when_pending_change_ocr_failed(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    report = await _create_report(db_session, nest.id, previous_file.id)
    await _create_visible_registry_task(
        db_session,
        nest.id,
        previous_file.id,
        issued_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    current_file = await _create_file(
        db_session, nest.id, _registry_ocr(owner="源泥좎닔")
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.SUCCESS,
    )
    await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
    )
    failed_ocr_task = OcrTask(
        nest_id=nest.id,
        file_id=current_file.id,
        celery_task_id="ocr-failed",
        status=TaskStatusEnum.FAILED,
    )
    db_session.add(failed_ocr_task)
    await db_session.commit()

    readiness = await get_registry_reissue_readiness(
        db_session,
        nest.id,
        user.id,
        source_status.id,
    )

    assert readiness.can_reissue is True
    assert readiness.reason == "READY"
    assert readiness.active_task_id is None
    assert readiness.previous_file_id == previous_file.id
    assert readiness.previous_report_id == report.id


@pytest.mark.asyncio
@pytest.mark.integration
async def test_manual_upload_context_allows_replace_after_reissue_success(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    previous_report = await _create_report(db_session, nest.id, previous_file.id)
    current_file = await _create_file(
        db_session, nest.id, _registry_ocr(owner="김철수")
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.SUCCESS,
    )
    reissue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        previous_report_id=previous_report.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
    )

    readiness = await get_registry_reissue_readiness(
        db_session,
        nest.id,
        user.id,
        source_status.id,
    )

    assert readiness.active_task_id == reissue_task.id
    assert await _get_manual_upload_context(db_session, readiness) == (
        previous_file.id,
        previous_report.id,
        REGISTRY_REISSUE,
    )


@pytest.mark.asyncio
@pytest.mark.integration
async def test_manual_upload_context_allows_replace_after_final_issue_success(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    previous_report = await _create_report(db_session, nest.id, previous_file.id)
    current_file = await _create_file(
        db_session,
        nest.id,
        _registry_ocr(owner="김철수"),
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_FINAL_ISSUE,
        ChecklistStatusEnum.SUCCESS,
    )
    final_issue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        previous_report_id=previous_report.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
        source_item_key=REGISTRY_FINAL_ISSUE,
    )

    readiness = await get_registry_reissue_readiness(
        db_session,
        nest.id,
        user.id,
        source_status.id,
    )

    assert readiness.active_task_id == final_issue_task.id
    assert await _get_manual_upload_context(db_session, readiness) == (
        previous_file.id,
        previous_report.id,
        REGISTRY_FINAL_ISSUE,
    )


@pytest.mark.asyncio
@pytest.mark.integration
async def test_request_registry_issue_creates_new_task_after_pending_change_success(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    previous_report = await _create_report(db_session, nest.id, previous_file.id)
    current_file = await _create_file(
        db_session,
        nest.id,
        _registry_ocr(owner="김철수"),
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_FINAL_ISSUE,
        ChecklistStatusEnum.SUCCESS,
    )
    existing_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        previous_report_id=previous_report.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
        source_item_key=REGISTRY_FINAL_ISSUE,
    )

    class _CeleryResult:
        id = "celery-new-registry-issue"

    monkeypatch.setattr(
        "app.domains.checklist.services.reissue_service.celery_app.send_task",
        lambda *args, **kwargs: _CeleryResult(),
    )

    new_task = await request_registry_reissue(
        db_session,
        nest.id,
        user.id,
        source_status.id,
    )

    assert new_task.id != existing_task.id
    assert new_task.status == TaskStatusEnum.PENDING
    assert new_task.previous_file_id == previous_file.id
    assert new_task.previous_report_id == previous_report.id
    assert new_task.source_item_key == REGISTRY_FINAL_ISSUE


@pytest.mark.asyncio
@pytest.mark.integration
async def test_reissue_status_marks_issuance_only_without_compare(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    current_file = await _create_file(
        db_session,
        nest.id,
        _registry_ocr(area="84.12 m<sup>2</sup>"),
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.TODO,
    )
    target_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REANALYZE,
        ChecklistStatusEnum.LOCKED,
    )
    await _create_success_ocr_task(db_session, nest.id, current_file.id)
    reissue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
    )

    await get_registry_reissue_status(
        db_session,
        nest.id,
        user.id,
        reissue_task.id,
    )

    await db_session.refresh(reissue_task)
    await db_session.refresh(source_status)
    await db_session.refresh(target_status)
    assert reissue_task.change_status == RegistryChangeStatusEnum.PENDING
    assert source_status.status == ChecklistStatusEnum.SUCCESS
    assert target_status.status == ChecklistStatusEnum.TODO

    await get_registry_reissue_analysis_status(
        db_session,
        nest.id,
        user.id,
        target_status.id,
    )

    await db_session.refresh(reissue_task)
    assert reissue_task.change_status == RegistryChangeStatusEnum.UNCHANGED


@pytest.mark.asyncio
@pytest.mark.integration
async def test_lazy_compare_unchanged_marks_source_and_target_success(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    current_file = await _create_file(
        db_session,
        nest.id,
        _registry_ocr(area="84.12 m<sup>2</sup>"),
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.TODO,
    )
    target_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REANALYZE,
        ChecklistStatusEnum.LOCKED,
    )
    await _create_success_ocr_task(db_session, nest.id, current_file.id)
    reissue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
    )

    await _maybe_compare_registry_reissue(db_session, reissue_task.id)

    await db_session.refresh(reissue_task)
    await db_session.refresh(source_status)
    await db_session.refresh(target_status)
    assert reissue_task.change_status == RegistryChangeStatusEnum.UNCHANGED
    assert reissue_task.change_checked_at is not None
    assert source_status.status == ChecklistStatusEnum.SUCCESS
    assert target_status.status == ChecklistStatusEnum.SUCCESS


@pytest.mark.asyncio
@pytest.mark.integration
async def test_lazy_compare_changed_keeps_target_waiting_for_reanalysis(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(
        db_session, nest.id, _registry_ocr(owner="홍길동")
    )
    current_file = await _create_file(
        db_session, nest.id, _registry_ocr(owner="김철수")
    )
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.TODO,
    )
    target_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REANALYZE,
        ChecklistStatusEnum.LOCKED,
    )
    await _create_success_ocr_task(db_session, nest.id, current_file.id)
    reissue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
    )

    await _maybe_compare_registry_reissue(db_session, reissue_task.id)

    await db_session.refresh(reissue_task)
    await db_session.refresh(source_status)
    await db_session.refresh(target_status)
    assert reissue_task.change_status == RegistryChangeStatusEnum.CHANGED
    assert reissue_task.change_checked_at is not None
    assert source_status.status == ChecklistStatusEnum.SUCCESS
    assert target_status.status == ChecklistStatusEnum.TODO


@pytest.mark.asyncio
@pytest.mark.integration
async def test_lazy_compare_missing_source_status_marks_failed(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    current_file = await _create_file(db_session, nest.id, _registry_ocr())
    await _create_success_ocr_task(db_session, nest.id, current_file.id)
    reissue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        current_file_id=current_file.id,
        source_status_id=uuid.uuid4(),
    )

    await _maybe_compare_registry_reissue(db_session, reissue_task.id)

    await db_session.refresh(reissue_task)
    assert reissue_task.change_status == RegistryChangeStatusEnum.FAILED
    assert reissue_task.change_checked_at is not None


@pytest.mark.asyncio
@pytest.mark.integration
async def test_lazy_compare_invalid_source_item_key_marks_failed(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    previous_file = await _create_file(db_session, nest.id, _registry_ocr())
    current_file = await _create_file(db_session, nest.id, _registry_ocr())
    source_status = await _create_status(
        db_session,
        nest.id,
        REGISTRY_REISSUE,
        ChecklistStatusEnum.TODO,
    )
    await _create_success_ocr_task(db_session, nest.id, current_file.id)
    reissue_task = await _create_reissue_task(
        db_session,
        nest.id,
        previous_file_id=previous_file.id,
        current_file_id=current_file.id,
        source_status_id=source_status.id,
        source_item_key="UNKNOWN_SOURCE_ITEM",
    )

    await _maybe_compare_registry_reissue(db_session, reissue_task.id)

    await db_session.refresh(reissue_task)
    assert reissue_task.change_status == RegistryChangeStatusEnum.FAILED
    assert reissue_task.change_checked_at is not None
