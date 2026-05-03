"""tasks.py 단위 테스트 — TD-274 cleanup_stale_tasks 분류 함수 검증."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from app.domains.checklist.tasks import (
    CLAUSE_PROCESSING_TIMEOUT,
    ISSUANCE_PROCESSING_TIMEOUT,
    OCR_PENDING_TIMEOUT,
    OCR_PROCESSING_TIMEOUT,
    _classify_stale_clause_task,
    _classify_stale_issuance_task,
    _classify_stale_ocr_task,
)
from app.domains.clause.policy import (
    PENDING_CLAUSE_TASK_TIMEOUT as CLAUSE_PENDING_TIMEOUT,
)
from app.models.clause import ClauseTask
from app.models.enums import (
    ClauseErrorCodeEnum,
    IssuanceErrorCodeEnum,
    OcrErrorCodeEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.ocr import OcrTask

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _redis(*, key_exists: bool = True) -> MagicMock:
    """worker heartbeat Redis 클라이언트 mock."""
    r = MagicMock()
    r.exists.return_value = 1 if key_exists else 0
    return r


def _ocr_task(
    *,
    status: TaskStatusEnum,
    created_at: datetime = NOW,
    updated_at: datetime = NOW,
    worker_id: str | None = None,
) -> MagicMock:
    task = MagicMock(spec=OcrTask)
    task.status = status
    task.created_at = created_at
    task.updated_at = updated_at
    task.worker_id = worker_id
    return task


def _clause_task(
    *,
    status: TaskStatusEnum,
    created_at: datetime = NOW,
    updated_at: datetime = NOW,
    worker_id: str | None = None,
) -> MagicMock:
    task = MagicMock(spec=ClauseTask)
    task.status = status
    task.created_at = created_at
    task.updated_at = updated_at
    task.worker_id = worker_id
    return task


def _issuance_task(
    *,
    status: TaskStatusEnum,
    created_at: datetime = NOW,
    updated_at: datetime = NOW,
    worker_id: str | None = None,
) -> MagicMock:
    task = MagicMock(spec=IssuanceTask)
    task.status = status
    task.created_at = created_at
    task.updated_at = updated_at
    task.worker_id = worker_id
    return task


# ---------------------------------------------------------------------------
# _classify_stale_ocr_task
# ---------------------------------------------------------------------------


class TestClassifyStaleOcrTask:
    """_classify_stale_ocr_task 분기별 단위 테스트."""

    # PENDING 분기

    def test_pending_within_timeout_returns_none(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - OCR_PENDING_TIMEOUT + timedelta(seconds=1),
        )
        assert _classify_stale_ocr_task(task, NOW, _redis()) is None

    def test_pending_exactly_at_timeout_is_stale(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - OCR_PENDING_TIMEOUT,
        )
        assert (
            _classify_stale_ocr_task(task, NOW, _redis())
            == OcrErrorCodeEnum.STALE_PENDING
        )

    def test_pending_past_timeout_returns_stale_pending(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - OCR_PENDING_TIMEOUT - timedelta(seconds=1),
        )
        assert (
            _classify_stale_ocr_task(task, NOW, _redis())
            == OcrErrorCodeEnum.STALE_PENDING
        )

    def test_pending_naive_datetime_treated_as_utc(self) -> None:
        naive_created_at = (NOW - OCR_PENDING_TIMEOUT - timedelta(seconds=1)).replace(
            tzinfo=None
        )
        task = _ocr_task(status=TaskStatusEnum.PENDING, created_at=naive_created_at)
        assert (
            _classify_stale_ocr_task(task, NOW, _redis())
            == OcrErrorCodeEnum.STALE_PENDING
        )

    # PROCESSING 분기 — WORKER_DEAD

    def test_processing_worker_dead_when_heartbeat_missing(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - timedelta(minutes=1),
            worker_id="ocr-worker-1",
        )
        assert (
            _classify_stale_ocr_task(task, NOW, _redis(key_exists=False))
            == OcrErrorCodeEnum.WORKER_DEAD
        )

    def test_processing_alive_worker_not_worker_dead(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - timedelta(minutes=1),
            worker_id="ocr-worker-1",
        )
        assert _classify_stale_ocr_task(task, NOW, _redis(key_exists=True)) is None

    def test_processing_no_worker_id_skips_worker_dead(self) -> None:
        """worker_id 없는 구버전 태스크는 WORKER_DEAD 판정 없이 시간 기준만 적용."""
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - timedelta(minutes=1),
            worker_id=None,
        )
        assert _classify_stale_ocr_task(task, NOW, _redis(key_exists=False)) is None

    # PROCESSING 분기 — STALE_PROCESSING

    def test_processing_within_timeout_returns_none(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - OCR_PROCESSING_TIMEOUT + timedelta(seconds=1),
            worker_id=None,
        )
        assert _classify_stale_ocr_task(task, NOW, _redis()) is None

    def test_processing_exactly_at_timeout_is_stale(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - OCR_PROCESSING_TIMEOUT,
            worker_id=None,
        )
        assert (
            _classify_stale_ocr_task(task, NOW, _redis())
            == OcrErrorCodeEnum.STALE_PROCESSING
        )

    def test_processing_past_timeout_returns_stale_processing(self) -> None:
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - OCR_PROCESSING_TIMEOUT - timedelta(seconds=1),
            worker_id=None,
        )
        assert (
            _classify_stale_ocr_task(task, NOW, _redis())
            == OcrErrorCodeEnum.STALE_PROCESSING
        )

    def test_processing_naive_updated_at_treated_as_utc(self) -> None:
        naive_updated_at = (
            NOW - OCR_PROCESSING_TIMEOUT - timedelta(seconds=1)
        ).replace(tzinfo=None)
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=naive_updated_at,
            worker_id=None,
        )
        assert (
            _classify_stale_ocr_task(task, NOW, _redis())
            == OcrErrorCodeEnum.STALE_PROCESSING
        )

    # WORKER_DEAD가 STALE_PROCESSING보다 우선

    def test_worker_dead_takes_priority_over_stale_processing(self) -> None:
        """heartbeat 만료 + 시간 초과 동시 발생 시 WORKER_DEAD 반환."""
        task = _ocr_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - OCR_PROCESSING_TIMEOUT - timedelta(minutes=10),
            worker_id="ocr-worker-dead",
        )
        assert (
            _classify_stale_ocr_task(task, NOW, _redis(key_exists=False))
            == OcrErrorCodeEnum.WORKER_DEAD
        )

    # 종료 상태는 분류 대상 아님

    def test_success_task_returns_none(self) -> None:
        task = _ocr_task(status=TaskStatusEnum.SUCCESS)
        assert _classify_stale_ocr_task(task, NOW, _redis()) is None

    def test_failed_task_returns_none(self) -> None:
        task = _ocr_task(status=TaskStatusEnum.FAILED)
        assert _classify_stale_ocr_task(task, NOW, _redis()) is None


# ---------------------------------------------------------------------------
# _classify_stale_clause_task
# ---------------------------------------------------------------------------


class TestClassifyStaleClauseTask:
    """_classify_stale_clause_task 분기별 단위 테스트."""

    # PENDING 분기

    def test_pending_within_timeout_returns_none(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - CLAUSE_PENDING_TIMEOUT + timedelta(seconds=1),
        )
        assert _classify_stale_clause_task(task, NOW, _redis()) is None

    def test_pending_exactly_at_timeout_is_stale(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - CLAUSE_PENDING_TIMEOUT,
        )
        assert (
            _classify_stale_clause_task(task, NOW, _redis())
            == ClauseErrorCodeEnum.STALE_PENDING
        )

    def test_pending_past_timeout_returns_stale_pending(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - CLAUSE_PENDING_TIMEOUT - timedelta(seconds=1),
        )
        assert (
            _classify_stale_clause_task(task, NOW, _redis())
            == ClauseErrorCodeEnum.STALE_PENDING
        )

    def test_pending_naive_datetime_treated_as_utc(self) -> None:
        naive_created_at = (
            NOW - CLAUSE_PENDING_TIMEOUT - timedelta(seconds=1)
        ).replace(tzinfo=None)
        task = _clause_task(status=TaskStatusEnum.PENDING, created_at=naive_created_at)
        assert (
            _classify_stale_clause_task(task, NOW, _redis())
            == ClauseErrorCodeEnum.STALE_PENDING
        )

    # PROCESSING 분기

    def test_processing_within_timeout_returns_none(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - CLAUSE_PROCESSING_TIMEOUT + timedelta(seconds=1),
            worker_id="clause-worker-1",
        )
        assert _classify_stale_clause_task(task, NOW, _redis(key_exists=True)) is None

    def test_processing_exactly_at_timeout_is_stale(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - CLAUSE_PROCESSING_TIMEOUT,
        )
        assert (
            _classify_stale_clause_task(task, NOW, _redis())
            == ClauseErrorCodeEnum.STALE_PROCESSING
        )

    def test_processing_past_timeout_returns_stale_processing(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - CLAUSE_PROCESSING_TIMEOUT - timedelta(seconds=1),
        )
        assert (
            _classify_stale_clause_task(task, NOW, _redis())
            == ClauseErrorCodeEnum.STALE_PROCESSING
        )

    def test_processing_naive_updated_at_treated_as_utc(self) -> None:
        naive_updated_at = (
            NOW - CLAUSE_PROCESSING_TIMEOUT - timedelta(seconds=1)
        ).replace(tzinfo=None)
        task = _clause_task(
            status=TaskStatusEnum.PROCESSING, updated_at=naive_updated_at
        )
        assert (
            _classify_stale_clause_task(task, NOW, _redis())
            == ClauseErrorCodeEnum.STALE_PROCESSING
        )

    def test_processing_worker_dead_returns_worker_dead(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - timedelta(seconds=1),
            worker_id="clause-worker-1",
        )
        assert (
            _classify_stale_clause_task(task, NOW, _redis(key_exists=False))
            == ClauseErrorCodeEnum.WORKER_DEAD
        )

    def test_processing_no_worker_id_skips_heartbeat_check(self) -> None:
        task = _clause_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - CLAUSE_PROCESSING_TIMEOUT - timedelta(seconds=1),
            worker_id=None,
        )
        assert (
            _classify_stale_clause_task(task, NOW, _redis(key_exists=False))
            == ClauseErrorCodeEnum.STALE_PROCESSING
        )

    # 종료 상태는 분류 대상 아님

    def test_success_task_returns_none(self) -> None:
        task = _clause_task(status=TaskStatusEnum.SUCCESS)
        assert _classify_stale_clause_task(task, NOW, _redis()) is None

    def test_failed_task_returns_none(self) -> None:
        task = _clause_task(status=TaskStatusEnum.FAILED)
        assert _classify_stale_clause_task(task, NOW, _redis()) is None


# ---------------------------------------------------------------------------
# _classify_stale_issuance_task
# ---------------------------------------------------------------------------


class TestClassifyStaleIssuanceTask:
    """_classify_stale_issuance_task 분기별 단위 테스트."""

    # PENDING 분기

    def test_pending_within_timeout_returns_none(self) -> None:
        from app.domains.checklist.services.issuance_service import (
            PENDING_ISSUANCE_TASK_TIMEOUT,
        )

        task = _issuance_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - PENDING_ISSUANCE_TASK_TIMEOUT + timedelta(seconds=1),
        )
        assert _classify_stale_issuance_task(task, NOW, _redis()) is None

    def test_pending_past_timeout_returns_stale_pending(self) -> None:
        from app.domains.checklist.services.issuance_service import (
            PENDING_ISSUANCE_TASK_TIMEOUT,
        )

        task = _issuance_task(
            status=TaskStatusEnum.PENDING,
            created_at=NOW - PENDING_ISSUANCE_TASK_TIMEOUT - timedelta(seconds=1),
        )
        assert (
            _classify_stale_issuance_task(task, NOW, _redis())
            == IssuanceErrorCodeEnum.STALE_PENDING
        )

    # PROCESSING 분기 — WORKER_DEAD

    def test_processing_worker_dead_when_heartbeat_missing(self) -> None:
        task = _issuance_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - timedelta(minutes=1),
            worker_id="issuance-worker-1",
        )
        assert (
            _classify_stale_issuance_task(task, NOW, _redis(key_exists=False))
            == IssuanceErrorCodeEnum.WORKER_DEAD
        )

    def test_processing_alive_worker_not_worker_dead(self) -> None:
        task = _issuance_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - timedelta(minutes=1),
            worker_id="issuance-worker-1",
        )
        assert _classify_stale_issuance_task(task, NOW, _redis(key_exists=True)) is None

    def test_processing_no_worker_id_skips_worker_dead(self) -> None:
        task = _issuance_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - timedelta(minutes=1),
            worker_id=None,
        )
        assert (
            _classify_stale_issuance_task(task, NOW, _redis(key_exists=False)) is None
        )

    # PROCESSING 분기 — STALE_PROCESSING

    def test_processing_within_timeout_returns_none(self) -> None:
        task = _issuance_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - ISSUANCE_PROCESSING_TIMEOUT + timedelta(seconds=1),
            worker_id=None,
        )
        assert _classify_stale_issuance_task(task, NOW, _redis()) is None

    def test_processing_past_timeout_returns_stale_processing(self) -> None:
        task = _issuance_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - ISSUANCE_PROCESSING_TIMEOUT - timedelta(seconds=1),
            worker_id=None,
        )
        assert (
            _classify_stale_issuance_task(task, NOW, _redis())
            == IssuanceErrorCodeEnum.STALE_PROCESSING
        )

    def test_worker_dead_takes_priority_over_stale_processing(self) -> None:
        task = _issuance_task(
            status=TaskStatusEnum.PROCESSING,
            updated_at=NOW - ISSUANCE_PROCESSING_TIMEOUT - timedelta(minutes=10),
            worker_id="issuance-worker-dead",
        )
        assert (
            _classify_stale_issuance_task(task, NOW, _redis(key_exists=False))
            == IssuanceErrorCodeEnum.WORKER_DEAD
        )

    # 종료 상태는 분류 대상 아님

    def test_success_task_returns_none(self) -> None:
        task = _issuance_task(status=TaskStatusEnum.SUCCESS)
        assert _classify_stale_issuance_task(task, NOW, _redis()) is None

    def test_failed_task_returns_none(self) -> None:
        task = _issuance_task(status=TaskStatusEnum.FAILED)
        assert _classify_stale_issuance_task(task, NOW, _redis()) is None
