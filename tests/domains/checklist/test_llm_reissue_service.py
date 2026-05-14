from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.domains.checklist.exceptions import RegistryReissueNotReadyException
from app.domains.checklist.factory.item_keys import (
    REGISTRY_ANALYZE,
    REGISTRY_REANALYZE,
    REGISTRY_REISSUE,
)
from app.domains.checklist.services.llm_service import (
    _get_reissue_task_for_analysis,
    _mark_registry_analysis_success,
    _mark_reissue_reanalysis_success,
)
from app.models.enums import (
    ChecklistStatusEnum,
    DocumentTypeEnum,
    RegistryChangeStatusEnum,
    TaskStatusEnum,
)


def _reissue_task(**overrides: object) -> SimpleNamespace:
    values = {
        "id": uuid.uuid4(),
        "document_type": DocumentTypeEnum.REGISTRY,
        "status": TaskStatusEnum.SUCCESS,
        "file_id": uuid.uuid4(),
        "source_status_id": uuid.uuid4(),
        "source_item_key": REGISTRY_REISSUE,
        "change_status": RegistryChangeStatusEnum.CHANGED,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.asyncio
async def test_get_reissue_task_for_analysis_accepts_changed_success_task() -> None:
    db = SimpleNamespace(scalar=AsyncMock())
    task = _reissue_task()
    db.scalar.return_value = task

    result = await _get_reissue_task_for_analysis(
        db,
        nest_id=uuid.uuid4(),
        reissue_task_id=task.id,
    )

    assert result is task


@pytest.mark.asyncio
async def test_get_reissue_task_for_analysis_rejects_unchanged_task() -> None:
    db = SimpleNamespace(scalar=AsyncMock())
    task = _reissue_task(change_status=RegistryChangeStatusEnum.UNCHANGED)
    db.scalar.return_value = task

    with pytest.raises(RegistryReissueNotReadyException):
        await _get_reissue_task_for_analysis(
            db,
            nest_id=uuid.uuid4(),
            reissue_task_id=task.id,
        )


@pytest.mark.asyncio
async def test_mark_reissue_reanalysis_success_marks_target_checklist() -> None:
    db = SimpleNamespace(scalar=AsyncMock())
    nest_id = uuid.uuid4()
    user_id = uuid.uuid4()
    target_status = SimpleNamespace(
        id=uuid.uuid4(),
        item_key=REGISTRY_REANALYZE,
        status=ChecklistStatusEnum.TODO,
    )
    db.scalar.return_value = target_status

    with patch(
        "app.domains.checklist.services.llm_service.toggle_checklist_item",
        new_callable=AsyncMock,
    ) as mock_toggle:
        await _mark_reissue_reanalysis_success(
            db,
            nest_id=nest_id,
            user_id=user_id,
            reissue_task=_reissue_task(),
        )

    mock_toggle.assert_awaited_once_with(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        status_id=target_status.id,
        status=ChecklistStatusEnum.SUCCESS,
    )


@pytest.mark.asyncio
async def test_mark_reissue_reanalysis_success_skips_completed_target() -> None:
    db = SimpleNamespace(scalar=AsyncMock())
    db.scalar.return_value = SimpleNamespace(
        id=uuid.uuid4(),
        item_key=REGISTRY_REANALYZE,
        status=ChecklistStatusEnum.SUCCESS,
    )

    with patch(
        "app.domains.checklist.services.llm_service.toggle_checklist_item",
        new_callable=AsyncMock,
    ) as mock_toggle:
        await _mark_reissue_reanalysis_success(
            db,
            nest_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            reissue_task=_reissue_task(),
        )

    mock_toggle.assert_not_awaited()


@pytest.mark.asyncio
async def test_mark_registry_analysis_success_marks_source_checklist() -> None:
    db = SimpleNamespace(scalar=AsyncMock())
    nest_id = uuid.uuid4()
    user_id = uuid.uuid4()
    source_status = SimpleNamespace(
        id=uuid.uuid4(),
        item_key=REGISTRY_ANALYZE,
        status=ChecklistStatusEnum.TODO,
    )
    db.scalar.return_value = source_status

    with patch(
        "app.domains.checklist.services.llm_service.toggle_checklist_item",
        new_callable=AsyncMock,
    ) as mock_toggle:
        await _mark_registry_analysis_success(
            db,
            nest_id=nest_id,
            user_id=user_id,
            source_status_id=source_status.id,
        )

    mock_toggle.assert_awaited_once_with(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        status_id=source_status.id,
        status=ChecklistStatusEnum.SUCCESS,
    )


@pytest.mark.asyncio
async def test_mark_registry_analysis_success_skips_completed_source() -> None:
    db = SimpleNamespace(scalar=AsyncMock())
    db.scalar.return_value = SimpleNamespace(
        id=uuid.uuid4(),
        item_key=REGISTRY_ANALYZE,
        status=ChecklistStatusEnum.SUCCESS,
    )

    with patch(
        "app.domains.checklist.services.llm_service.toggle_checklist_item",
        new_callable=AsyncMock,
    ) as mock_toggle:
        await _mark_registry_analysis_success(
            db,
            nest_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            source_status_id=uuid.uuid4(),
        )

    mock_toggle.assert_not_awaited()
