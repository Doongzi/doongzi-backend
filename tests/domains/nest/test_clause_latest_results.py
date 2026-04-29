"""_build_clause_latest_results 단위 테스트 — clauses 순서 보존, status별 매핑 검증.

`get_latest_clause_tasks_by_input`을 patch하여 응답 빌드 로직만 격리 검증한다.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.domains.nest.service import _build_clause_latest_results
from app.models.clause import ClauseAnalysis
from app.models.enums import ClauseErrorCodeEnum, ClauseStatusEnum, TaskStatusEnum

NEST_ID = uuid.UUID("3922a2a8-beff-4200-bab8-6a4884a1ccb1")
PATCH_TARGET = "app.domains.nest.service.get_latest_clause_tasks_by_input"


def _mock_nest(clauses):
    nest = MagicMock()
    nest.id = NEST_ID
    nest.clauses = clauses
    return nest


def _mock_task(*, status: TaskStatusEnum, error_code=None, analysis=None):
    task = MagicMock()
    task.id = uuid.uuid4()
    task.status = status
    task.error_code = error_code
    task.analysis = analysis
    return task


def _real_analysis() -> ClauseAnalysis:
    """ClauseAnalysisData.model_validate가 from_attributes로 읽을 수 있는 ORM 인스턴스."""
    analysis = ClauseAnalysis(
        task_id=uuid.uuid4(),
        status=ClauseStatusEnum.NORMAL,
        category=None,
        legal_basis=None,
        explanation="정상 조항",
        tenant_advice=None,
        rag_sources=[],
        model_used="gpt-5-mini",
    )
    analysis.created_at = datetime(2026, 4, 28, tzinfo=timezone.utc)
    return analysis


@pytest.mark.asyncio
async def test_build_returns_empty_when_clauses_none(monkeypatch):
    nest = _mock_nest(clauses=None)
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert result == []


@pytest.mark.asyncio
async def test_build_returns_empty_when_clauses_empty(monkeypatch):
    nest = _mock_nest(clauses=[])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert result == []


@pytest.mark.asyncio
async def test_build_preserves_clause_order(monkeypatch):
    """nest.clauses 순서가 응답 순서로 그대로 유지된다."""
    nest = _mock_nest(clauses=["B", "A", "C"])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert [r.input_clause for r in result] == ["B", "A", "C"]
    assert all(r.task_id is None for r in result)
    assert all(r.status is None for r in result)
    assert all(r.analysis is None for r in result)


@pytest.mark.asyncio
async def test_build_returns_null_row_for_clause_without_task(monkeypatch):
    """task가 없는 특약은 input_clause만 채운 빈 row로 내려간다."""
    nest = _mock_nest(clauses=["A"])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert len(result) == 1
    assert result[0].input_clause == "A"
    assert result[0].task_id is None
    assert result[0].status is None
    assert result[0].error_code is None
    assert result[0].analysis is None


@pytest.mark.asyncio
async def test_build_maps_pending_task_without_analysis(monkeypatch):
    pending_task = _mock_task(status=TaskStatusEnum.PENDING)
    nest = _mock_nest(clauses=["A"])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={"A": pending_task}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert result[0].task_id == pending_task.id
    assert result[0].status == TaskStatusEnum.PENDING
    assert result[0].analysis is None


@pytest.mark.asyncio
async def test_build_maps_processing_task_without_analysis(monkeypatch):
    processing_task = _mock_task(status=TaskStatusEnum.PROCESSING)
    nest = _mock_nest(clauses=["A"])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={"A": processing_task}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert result[0].status == TaskStatusEnum.PROCESSING
    assert result[0].analysis is None


@pytest.mark.asyncio
async def test_build_maps_failed_task_with_error_code(monkeypatch):
    failed_task = _mock_task(
        status=TaskStatusEnum.FAILED,
        error_code=ClauseErrorCodeEnum.LLM_FAILED,
    )
    nest = _mock_nest(clauses=["A"])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={"A": failed_task}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert result[0].status == TaskStatusEnum.FAILED
    assert result[0].error_code == ClauseErrorCodeEnum.LLM_FAILED
    assert result[0].analysis is None


@pytest.mark.asyncio
async def test_build_skips_analysis_when_success_but_analysis_missing(monkeypatch):
    """SUCCESS인데 analysis가 None인 비정상 케이스 — 방어 분기 검증."""
    weird_task = _mock_task(status=TaskStatusEnum.SUCCESS, analysis=None)
    nest = _mock_nest(clauses=["A"])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={"A": weird_task}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert result[0].status == TaskStatusEnum.SUCCESS
    assert result[0].analysis is None


@pytest.mark.asyncio
async def test_build_includes_analysis_for_success_task(monkeypatch):
    """SUCCESS + analysis 있는 정상 케이스 — model_validate 매핑 검증."""
    analysis = _real_analysis()
    success_task = _mock_task(status=TaskStatusEnum.SUCCESS, analysis=analysis)
    nest = _mock_nest(clauses=["A"])
    monkeypatch.setattr(PATCH_TARGET, AsyncMock(return_value={"A": success_task}))

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert result[0].status == TaskStatusEnum.SUCCESS
    assert result[0].analysis is not None
    assert result[0].analysis.status == ClauseStatusEnum.NORMAL
    assert result[0].analysis.explanation == "정상 조항"
    assert result[0].analysis.model_used == "gpt-5-mini"


@pytest.mark.asyncio
async def test_build_mixed_clauses_in_one_response(monkeypatch):
    """순서·매핑 복합: SUCCESS + PENDING + 미발행이 한 응답 안에 섞인 케이스."""
    success_task = _mock_task(status=TaskStatusEnum.SUCCESS, analysis=_real_analysis())
    pending_task = _mock_task(status=TaskStatusEnum.PENDING)
    nest = _mock_nest(clauses=["X", "Y", "Z"])

    monkeypatch.setattr(
        PATCH_TARGET,
        AsyncMock(return_value={"X": success_task, "Y": pending_task}),
    )

    result = await _build_clause_latest_results(MagicMock(), nest)

    assert [r.input_clause for r in result] == ["X", "Y", "Z"]
    assert result[0].status == TaskStatusEnum.SUCCESS
    assert result[0].analysis is not None
    assert result[1].status == TaskStatusEnum.PENDING
    assert result[1].analysis is None
    assert result[2].task_id is None
    assert result[2].status is None
