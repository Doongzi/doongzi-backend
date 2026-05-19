"""issuance_service.py 단위/통합 테스트."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.exceptions import ActiveRegistryIssuanceExistsException
from app.domains.checklist.services.issuance_service import (
    PENDING_ISSUANCE_TASK_TIMEOUT,
    _is_stale_pending_task,
    _mark_visible_to_user,
    request_issuance,
)
from app.models.analysis import File as FileModel
from app.models.enums import (
    ContractTypeEnum,
    DocumentTypeEnum,
    IssuanceErrorCodeEnum,
    IssuanceTriggeredByEnum,
    PropertyTypeEnum,
    ProviderEnum,
    RegistryChangeStatusEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest, PropertyType
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(db_session: AsyncSession) -> User:
    """테스트용 User를 생성합니다."""
    suffix = uuid.uuid4().hex[:8]
    user = User(
        email=f"test_{suffix}@example.com",
        nickname=f"테스터{suffix}",
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_nest(db_session: AsyncSession, user_id: uuid.UUID) -> Nest:
    """테스트용 Nest를 생성합니다."""
    result = await db_session.execute(
        select(PropertyType).where(PropertyType.code == PropertyTypeEnum.APARTMENT)
    )
    pt = result.scalar_one_or_none()
    if pt is None:
        pt = PropertyType(code=PropertyTypeEnum.APARTMENT, name="아파트")
        db_session.add(pt)
        await db_session.commit()
        await db_session.refresh(pt)

    nest = Nest(
        user_id=user_id,
        type_id=pt.id,
        address_road="서울특별시 강남구 테헤란로 1",
        contract_type=ContractTypeEnum.JEONSE,
        deposit=300000000,
        rent=0,
        name="테스트 둥지",
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


async def _create_issuance_task(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
    status: TaskStatusEnum = TaskStatusEnum.PENDING,
    triggered_by: IssuanceTriggeredByEnum = IssuanceTriggeredByEnum.AUTO,
    created_at: datetime | None = None,
    file_id: uuid.UUID | None = None,
    visible_to_user_at: datetime | None = None,
) -> IssuanceTask:
    """테스트용 IssuanceTask를 생성합니다."""
    task = IssuanceTask(
        nest_id=nest_id,
        document_type=doc_type,
        status=status,
        triggered_by=triggered_by,
        file_id=file_id,
        visible_to_user_at=visible_to_user_at,
    )
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    if created_at is not None:
        task.created_at = created_at
        await db_session.commit()
        await db_session.refresh(task)

    return task


async def _create_file(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
) -> FileModel:
    """테스트용 File 레코드를 생성합니다."""
    file_record = FileModel(
        nest_id=nest_id,
        document_type=doc_type,
        s3_url=f"issuance/{doc_type.value.lower()}/{nest_id}/test.pdf",
    )
    db_session.add(file_record)
    await db_session.commit()
    await db_session.refresh(file_record)
    return file_record


# ---------------------------------------------------------------------------
# _is_stale_pending_task 테스트
# ---------------------------------------------------------------------------


class TestIsStaleTask:
    """_is_stale_pending_task 순수 함수 테스트."""

    def test_pending_task_within_timeout_is_not_stale(self) -> None:
        """타임아웃 이내의 PENDING 작업은 stale이 아닙니다."""
        task = MagicMock(spec=IssuanceTask)
        task.status = TaskStatusEnum.PENDING
        task.created_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        now = task.created_at + PENDING_ISSUANCE_TASK_TIMEOUT - timedelta(seconds=1)
        assert _is_stale_pending_task(task, now) is False

    def test_pending_task_past_timeout_is_stale(self) -> None:
        """타임아웃을 초과한 PENDING 작업은 stale입니다."""
        task = MagicMock(spec=IssuanceTask)
        task.status = TaskStatusEnum.PENDING
        task.created_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        now = task.created_at + PENDING_ISSUANCE_TASK_TIMEOUT
        assert _is_stale_pending_task(task, now) is True

    def test_pending_task_exactly_at_timeout_is_stale(self) -> None:
        """타임아웃 경계값(정확히 5분)에서는 stale로 판단합니다."""
        task = MagicMock(spec=IssuanceTask)
        task.status = TaskStatusEnum.PENDING
        task.created_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        now = task.created_at + PENDING_ISSUANCE_TASK_TIMEOUT
        assert _is_stale_pending_task(task, now) is True

    def test_processing_task_is_never_stale(self) -> None:
        """PROCESSING 상태는 stale 검사 대상이 아닙니다."""
        task = MagicMock(spec=IssuanceTask)
        task.status = TaskStatusEnum.PROCESSING
        task.created_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        now = task.created_at + timedelta(hours=1)
        assert _is_stale_pending_task(task, now) is False

    def test_success_task_is_never_stale(self) -> None:
        """SUCCESS 상태는 stale 검사 대상이 아닙니다."""
        task = MagicMock(spec=IssuanceTask)
        task.status = TaskStatusEnum.SUCCESS
        task.created_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        now = task.created_at + timedelta(hours=1)
        assert _is_stale_pending_task(task, now) is False

    def test_naive_datetime_treated_as_utc(self) -> None:
        """tzinfo 없는 naive datetime은 UTC로 간주합니다."""
        task = MagicMock(spec=IssuanceTask)
        task.status = TaskStatusEnum.PENDING
        task.created_at = datetime(2026, 1, 1, 12, 0, 0)  # naive

        now = (
            datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
            + PENDING_ISSUANCE_TASK_TIMEOUT
        )
        assert _is_stale_pending_task(task, now) is True


# ---------------------------------------------------------------------------
# _mark_visible_to_user 테스트
# ---------------------------------------------------------------------------


class TestMarkVisibleToUser:
    """_mark_visible_to_user 순수 함수 테스트."""

    def test_user_request_marks_task_visible(self) -> None:
        """사용자 명시 요청이면 task를 사용자 노출 상태로 전환합니다."""
        task = MagicMock(spec=IssuanceTask)
        task.visible_to_user_at = None
        now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        result = _mark_visible_to_user(task, requested_by_user=True, now=now)

        assert result is True
        assert task.visible_to_user_at == now

    def test_auto_request_does_not_mark_visible(self) -> None:
        """백그라운드 자동 요청이면 사용자 노출 상태로 전환하지 않습니다."""
        task = MagicMock(spec=IssuanceTask)
        task.visible_to_user_at = None
        now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

        result = _mark_visible_to_user(task, requested_by_user=False, now=now)

        assert result is False
        assert task.visible_to_user_at is None


# ---------------------------------------------------------------------------
# request_issuance 통합 테스트
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestRequestIssuance:
    """request_issuance DB 통합 테스트 — Celery만 mock."""

    @pytest.mark.asyncio
    async def test_ledger_success_reuse(self, db_session: AsyncSession) -> None:
        """건축물대장(LEDGER)은 SUCCESS 태스크를 재사용합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        file_record = await _create_file(db_session, nest.id, DocumentTypeEnum.LEDGER)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.LEDGER,
            TaskStatusEnum.SUCCESS,
            file_id=file_record.id,
        )

        result = await request_issuance(
            db_session,
            nest.id,
            user.id,
            DocumentTypeEnum.LEDGER,
        )

        assert result.id == existing.id
        assert result.status == TaskStatusEnum.SUCCESS
        assert result.visible_to_user_at is None

    @pytest.mark.asyncio
    async def test_manual_ledger_request_marks_reused_success_visible(
        self,
        db_session: AsyncSession,
    ) -> None:
        """사용자 요청이 기존 AUTO SUCCESS 건축물대장을 visible 상태로 전환합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        file_record = await _create_file(db_session, nest.id, DocumentTypeEnum.LEDGER)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.LEDGER,
            TaskStatusEnum.SUCCESS,
            triggered_by=IssuanceTriggeredByEnum.AUTO,
            file_id=file_record.id,
        )

        result = await request_issuance(
            db_session,
            nest.id,
            user.id,
            DocumentTypeEnum.LEDGER,
            triggered_by=IssuanceTriggeredByEnum.MANUAL,
        )

        assert result.id == existing.id
        assert result.triggered_by == IssuanceTriggeredByEnum.AUTO
        assert result.visible_to_user_at is not None

    @pytest.mark.asyncio
    async def test_manual_ledger_request_repairs_success_task_missing_file_id(
        self,
        db_session: AsyncSession,
    ) -> None:
        """사용자 요청 시 file_id가 누락된 SUCCESS 태스크를 최신 파일로 보정합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        file_record = await _create_file(db_session, nest.id, DocumentTypeEnum.LEDGER)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.LEDGER,
            TaskStatusEnum.SUCCESS,
            triggered_by=IssuanceTriggeredByEnum.AUTO,
        )

        result = await request_issuance(
            db_session,
            nest.id,
            user.id,
            DocumentTypeEnum.LEDGER,
            triggered_by=IssuanceTriggeredByEnum.MANUAL,
        )

        assert result.id == existing.id
        assert result.file_id == file_record.id
        assert result.triggered_by == IssuanceTriggeredByEnum.AUTO
        assert result.visible_to_user_at is not None

    @pytest.mark.asyncio
    async def test_manual_ledger_request_adopts_orphan_file_without_dispatch(
        self,
        db_session: AsyncSession,
    ) -> None:
        """연결된 task가 없는 기존 건축물대장 파일은 새 발급 없이 채택합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        file_record = await _create_file(db_session, nest.id, DocumentTypeEnum.LEDGER)

        with patch(
            "app.domains.checklist.services.issuance_service.celery_app"
        ) as mock_celery:
            result = await request_issuance(
                db_session,
                nest.id,
                user.id,
                DocumentTypeEnum.LEDGER,
                triggered_by=IssuanceTriggeredByEnum.MANUAL,
            )

        assert result.status == TaskStatusEnum.SUCCESS
        assert result.file_id == file_record.id
        assert result.triggered_by == IssuanceTriggeredByEnum.MANUAL
        assert result.visible_to_user_at is not None
        mock_celery.send_task.assert_not_called()

    @pytest.mark.asyncio
    async def test_registry_no_success_reuse(self, db_session: AsyncSession) -> None:
        """등기부등본(REGISTRY)은 SUCCESS 태스크를 재사용하지 않고 새로 생성합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.REGISTRY,
            TaskStatusEnum.SUCCESS,
        )

        with patch(
            "app.domains.checklist.services.issuance_service.celery_app"
        ) as mock_celery:
            mock_celery.send_task.return_value = MagicMock(id="celery-test-123")

            result = await request_issuance(
                db_session,
                nest.id,
                user.id,
                DocumentTypeEnum.REGISTRY,
            )

        assert result.id != existing.id
        assert result.status == TaskStatusEnum.PENDING
        mock_celery.send_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_reuse_processing_task(self, db_session: AsyncSession) -> None:
        """PROCESSING 상태의 태스크가 있으면 재사용합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.REGISTRY,
            TaskStatusEnum.PROCESSING,
        )

        result = await request_issuance(
            db_session,
            nest.id,
            user.id,
            DocumentTypeEnum.REGISTRY,
        )

        assert result.id == existing.id
        assert result.status == TaskStatusEnum.PROCESSING

    @pytest.mark.asyncio
    async def test_reuse_fresh_pending_task(self, db_session: AsyncSession) -> None:
        """타임아웃 이내의 PENDING 태스크는 재사용합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.REGISTRY,
            TaskStatusEnum.PENDING,
        )

        result = await request_issuance(
            db_session,
            nest.id,
            user.id,
            DocumentTypeEnum.REGISTRY,
        )

        assert result.id == existing.id
        assert result.status == TaskStatusEnum.PENDING

    @pytest.mark.asyncio
    async def test_registry_reissue_success_pending_change_blocks_new_registry_issue(
        self,
        db_session: AsyncSession,
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.REGISTRY,
            TaskStatusEnum.SUCCESS,
            triggered_by=IssuanceTriggeredByEnum.MANUAL,
        )
        existing.source_status_id = uuid.uuid4()
        existing.source_item_key = "REGISTRY_REISSUE"
        existing.change_status = RegistryChangeStatusEnum.PENDING
        await db_session.commit()

        with pytest.raises(ActiveRegistryIssuanceExistsException):
            await request_issuance(
                db_session,
                nest.id,
                user.id,
                DocumentTypeEnum.REGISTRY,
            )

    @pytest.mark.asyncio
    async def test_stale_pending_task_gets_failed_and_new_task_created(
        self,
        db_session: AsyncSession,
    ) -> None:
        """타임아웃을 초과한 PENDING 태스크는 FAILED로 마킹하고 새 태스크를 생성합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        stale_time = (
            datetime.now(timezone.utc)
            - PENDING_ISSUANCE_TASK_TIMEOUT
            - timedelta(minutes=1)
        )
        stale_task = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.REGISTRY,
            TaskStatusEnum.PENDING,
            created_at=stale_time,
        )

        with patch(
            "app.domains.checklist.services.issuance_service.celery_app"
        ) as mock_celery:
            mock_celery.send_task.return_value = MagicMock(id="celery-new-123")

            result = await request_issuance(
                db_session,
                nest.id,
                user.id,
                DocumentTypeEnum.REGISTRY,
            )

        assert result.id != stale_task.id
        assert result.status == TaskStatusEnum.PENDING

        await db_session.refresh(stale_task)
        assert stale_task.status == TaskStatusEnum.FAILED
        assert stale_task.error_code == IssuanceErrorCodeEnum.STALE_PENDING

    @pytest.mark.asyncio
    async def test_manual_request_marks_auto_processing_task_visible(
        self,
        db_session: AsyncSession,
    ) -> None:
        """사용자 요청이 기존 AUTO PROCESSING 태스크를 visible 상태로 전환합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.REGISTRY,
            TaskStatusEnum.PROCESSING,
            triggered_by=IssuanceTriggeredByEnum.AUTO,
        )

        result = await request_issuance(
            db_session,
            nest.id,
            user.id,
            DocumentTypeEnum.REGISTRY,
            triggered_by=IssuanceTriggeredByEnum.MANUAL,
        )

        assert result.id == existing.id
        assert result.triggered_by == IssuanceTriggeredByEnum.AUTO
        assert result.visible_to_user_at is not None

    @pytest.mark.asyncio
    async def test_nest_not_found_raises_404(self, db_session: AsyncSession) -> None:
        """존재하지 않는 nest_id로 요청하면 NestNotFoundException이 발생합니다."""
        from app.domains.nest.exceptions import NestNotFoundException

        user = await _create_user(db_session)

        with pytest.raises(NestNotFoundException):
            await request_issuance(
                db_session,
                uuid.uuid4(),
                user.id,
                DocumentTypeEnum.REGISTRY,
            )

    @pytest.mark.asyncio
    async def test_wrong_user_raises_403(self, db_session: AsyncSession) -> None:
        """둥지 소유자가 아닌 사용자가 요청하면 NestPermissionException이 발생합니다."""
        from app.domains.nest.exceptions import NestPermissionException

        owner = await _create_user(db_session)
        other = await _create_user(db_session)
        nest = await _create_nest(db_session, owner.id)

        with pytest.raises(NestPermissionException):
            await request_issuance(
                db_session,
                nest.id,
                other.id,
                DocumentTypeEnum.REGISTRY,
            )

    @pytest.mark.asyncio
    async def test_ledger_force_skips_success_reuse(
        self,
        db_session: AsyncSession,
    ) -> None:
        """force=True이면 LEDGER SUCCESS 캐시를 건너뛰고 새 태스크를 dispatch합니다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.LEDGER,
            TaskStatusEnum.SUCCESS,
        )

        with patch(
            "app.domains.checklist.services.issuance_service.celery_app"
        ) as mock_celery:
            mock_celery.send_task.return_value = MagicMock(id="celery-force-123")

            result = await request_issuance(
                db_session,
                nest.id,
                user.id,
                DocumentTypeEnum.LEDGER,
                force=True,
            )

        assert result.id != existing.id
        assert result.status == TaskStatusEnum.PENDING
        mock_celery.send_task.assert_called_once()

    @pytest.mark.asyncio
    async def test_ledger_force_still_reuses_processing_task(
        self,
        db_session: AsyncSession,
    ) -> None:
        """force=True여도 PROCESSING 재사용은 유지됩니다(중복 dispatch 방지)."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        existing = await _create_issuance_task(
            db_session,
            nest.id,
            DocumentTypeEnum.LEDGER,
            TaskStatusEnum.PROCESSING,
        )

        result = await request_issuance(
            db_session,
            nest.id,
            user.id,
            DocumentTypeEnum.LEDGER,
            force=True,
        )

        assert result.id == existing.id
        assert result.status == TaskStatusEnum.PROCESSING

    @pytest.mark.asyncio
    async def test_celery_dispatch_failure_marks_task_failed(
        self,
        db_session: AsyncSession,
    ) -> None:
        """Celery dispatch 실패 시 태스크를 FAILED로 마킹하고 예외를 발생시킵니다."""
        from app.core.exceptions import InternalServerErrorException

        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)

        with patch(
            "app.domains.checklist.services.issuance_service.celery_app"
        ) as mock_celery:
            mock_celery.send_task.side_effect = ConnectionError("Redis down")

            with pytest.raises(InternalServerErrorException):
                await request_issuance(
                    db_session,
                    nest.id,
                    user.id,
                    DocumentTypeEnum.REGISTRY,
                )
