"""sync_contract_analyze_status 단위 테스트 — 양방향 sync 분기 검증.

`get_latest_clause_tasks_by_input`을 patch하여 분기 결정 로직만 격리 검증한다.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.domains.clause.service import (
    get_latest_clause_tasks_by_input,
    sync_contract_analyze_status,
)
from app.models.enums import ChecklistStatusEnum, TaskStatusEnum

NEST_ID = uuid.UUID("3922a2a8-beff-4200-bab8-6a4884a1ccb1")
PATCH_TARGET = "app.domains.clause.service.get_latest_clause_tasks_by_input"


def _mock_db() -> MagicMock:
    db = MagicMock()
    db.get = AsyncMock()
    db.scalar = AsyncMock()
    db.flush = AsyncMock()
    return db


def _mock_nest(clauses):
    nest = MagicMock()
    nest.clauses = clauses
    return nest


def _mock_checklist_status(status: ChecklistStatusEnum) -> MagicMock:
    cs = MagicMock()
    cs.status = status
    return cs


def _mock_task(status: TaskStatusEnum) -> MagicMock:
    task = MagicMock()
    task.status = status
    return task


@pytest.mark.asyncio
async def test_sync_skips_when_nest_missing():
    db = _mock_db()
    db.get.return_value = None

    await sync_contract_analyze_status(db, NEST_ID)

    db.scalar.assert_not_called()
    db.flush.assert_not_called()


@pytest.mark.asyncio
async def test_sync_skips_when_checklist_row_missing():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=["A"])
    db.scalar.return_value = None

    with patch(PATCH_TARGET, new=AsyncMock(return_value={})):
        await sync_contract_analyze_status(db, NEST_ID)

    db.flush.assert_not_called()


@pytest.mark.asyncio
async def test_sync_demotes_success_to_todo_when_clauses_none():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=None)
    cs = _mock_checklist_status(ChecklistStatusEnum.SUCCESS)
    db.scalar.return_value = cs

    with patch(PATCH_TARGET, new=AsyncMock(return_value={})):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.TODO
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_demotes_success_to_todo_when_clauses_empty():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=[])
    cs = _mock_checklist_status(ChecklistStatusEnum.SUCCESS)
    db.scalar.return_value = cs

    with patch(PATCH_TARGET, new=AsyncMock(return_value={})):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.TODO
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_promotes_to_success_when_all_tasks_succeed():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=["A", "B"])
    cs = _mock_checklist_status(ChecklistStatusEnum.TODO)
    db.scalar.return_value = cs

    latest = {
        "A": _mock_task(TaskStatusEnum.SUCCESS),
        "B": _mock_task(TaskStatusEnum.SUCCESS),
    }
    with patch(PATCH_TARGET, new=AsyncMock(return_value=latest)):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.SUCCESS
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_keeps_todo_when_some_task_pending():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=["A", "B"])
    cs = _mock_checklist_status(ChecklistStatusEnum.SUCCESS)
    db.scalar.return_value = cs

    latest = {
        "A": _mock_task(TaskStatusEnum.SUCCESS),
        "B": _mock_task(TaskStatusEnum.PENDING),
    }
    with patch(PATCH_TARGET, new=AsyncMock(return_value=latest)):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.TODO
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_keeps_todo_when_some_task_processing():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=["A", "B"])
    cs = _mock_checklist_status(ChecklistStatusEnum.SUCCESS)
    db.scalar.return_value = cs

    latest = {
        "A": _mock_task(TaskStatusEnum.SUCCESS),
        "B": _mock_task(TaskStatusEnum.PROCESSING),
    }
    with patch(PATCH_TARGET, new=AsyncMock(return_value=latest)):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.TODO
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_keeps_todo_when_some_task_failed():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=["A", "B"])
    cs = _mock_checklist_status(ChecklistStatusEnum.SUCCESS)
    db.scalar.return_value = cs

    latest = {
        "A": _mock_task(TaskStatusEnum.SUCCESS),
        "B": _mock_task(TaskStatusEnum.FAILED),
    }
    with patch(PATCH_TARGET, new=AsyncMock(return_value=latest)):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.TODO
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_keeps_todo_when_some_task_missing():
    """저장된 특약 중 하나가 latest map에 없는 경우(분석 요청 미발행/cascade 정합성 깨짐)."""
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=["A", "B"])
    cs = _mock_checklist_status(ChecklistStatusEnum.SUCCESS)
    db.scalar.return_value = cs

    latest = {"A": _mock_task(TaskStatusEnum.SUCCESS)}
    with patch(PATCH_TARGET, new=AsyncMock(return_value=latest)):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.TODO
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_sync_skips_flush_when_status_already_matches():
    db = _mock_db()
    db.get.return_value = _mock_nest(clauses=["A"])
    cs = _mock_checklist_status(ChecklistStatusEnum.SUCCESS)
    db.scalar.return_value = cs

    latest = {"A": _mock_task(TaskStatusEnum.SUCCESS)}
    with patch(PATCH_TARGET, new=AsyncMock(return_value=latest)):
        await sync_contract_analyze_status(db, NEST_ID)

    assert cs.status == ChecklistStatusEnum.SUCCESS
    db.flush.assert_not_called()


@pytest.mark.asyncio
async def test_get_latest_clause_tasks_returns_empty_when_no_clauses():
    """SQL 진입 가드 — clauses가 None/빈 배열이면 쿼리 없이 빈 dict."""
    db = MagicMock()
    db.execute = AsyncMock()

    assert await get_latest_clause_tasks_by_input(db, NEST_ID, None) == {}
    assert await get_latest_clause_tasks_by_input(db, NEST_ID, []) == {}

    db.execute.assert_not_called()
