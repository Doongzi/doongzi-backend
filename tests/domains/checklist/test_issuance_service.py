import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InternalServerErrorException
from app.domains.checklist.exceptions import IssuanceTaskNotFoundException
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.domains.checklist.services.issuance_service import (
    get_issuance_status,
    request_issuance,
)
from app.models.enums import (
    DocumentTypeEnum,
    IssuanceErrorCodeEnum,
    PropertyTypeEnum,
    ProviderEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest, PropertyType
from app.models.user import User


async def _create_user(db_session: AsyncSession, email: str) -> User:
    user = User(
        email=email,
        password="hashed-password",
        nickname=f"nick-{uuid.uuid4().hex[:8]}",
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.flush()
    return user


async def _create_property_type(db_session: AsyncSession) -> PropertyType:
    property_type = PropertyType(
        code=PropertyTypeEnum.APARTMENT,
        name="아파트",
    )
    db_session.add(property_type)
    await db_session.flush()
    return property_type


async def _create_nest(db_session: AsyncSession, user_id: uuid.UUID) -> Nest:
    property_type = await _create_property_type(db_session)
    nest = Nest(
        user_id=user_id,
        type_id=property_type.id,
        address_road="서울특별시 금천구 디지털로12길 15",
        address_detail="101동 1001호",
        name="테스트 둥지",
        deposit=1000,
        rent=50,
        memo=None,
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


@pytest.mark.asyncio
async def test_request_issuance_registry_success(db_session: AsyncSession) -> None:
    user = await _create_user(db_session, "issuance-service-success@example.com")
    nest = await _create_nest(db_session, user.id)

    with patch(
        "app.domains.checklist.services.issuance_service.celery_app.send_task",
        return_value=SimpleNamespace(id="celery-registry-123"),
    ) as mock_send:
        issuance_task = await request_issuance(
            db=db_session,
            nest_id=nest.id,
            user_id=user.id,
            doc_type=DocumentTypeEnum.REGISTRY,
        )

    assert issuance_task.status == TaskStatusEnum.PENDING
    assert issuance_task.document_type == DocumentTypeEnum.REGISTRY
    assert issuance_task.celery_task_id == "celery-registry-123"
    mock_send.assert_called_once_with(
        "checklist.issue_registry_task",
        args=[str(issuance_task.id)],
    )

    saved = await db_session.get(IssuanceTask, issuance_task.id)
    assert saved is not None
    assert saved.status == TaskStatusEnum.PENDING
    assert saved.celery_task_id == "celery-registry-123"


@pytest.mark.asyncio
async def test_request_issuance_reuses_active_task(db_session: AsyncSession) -> None:
    user = await _create_user(db_session, "issuance-service-reuse@example.com")
    nest = await _create_nest(db_session, user.id)

    existing_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.PENDING,
    )
    db_session.add(existing_task)
    await db_session.commit()

    with patch(
        "app.domains.checklist.services.issuance_service.celery_app.send_task"
    ) as mock_send:
        issuance_task = await request_issuance(
            db=db_session,
            nest_id=nest.id,
            user_id=user.id,
            doc_type=DocumentTypeEnum.REGISTRY,
        )

    assert issuance_task.id == existing_task.id
    mock_send.assert_not_called()

    result = await db_session.execute(
        select(IssuanceTask).where(IssuanceTask.nest_id == nest.id)
    )
    saved_tasks = result.scalars().all()
    assert len(saved_tasks) == 1


@pytest.mark.asyncio
async def test_request_issuance_marks_failed_when_dispatch_fails(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session, "issuance-service-fail@example.com")
    nest = await _create_nest(db_session, user.id)

    with patch(
        "app.domains.checklist.services.issuance_service.celery_app.send_task",
        side_effect=RuntimeError("broker down"),
    ):
        with pytest.raises(InternalServerErrorException):
            await request_issuance(
                db=db_session,
                nest_id=nest.id,
                user_id=user.id,
                doc_type=DocumentTypeEnum.LEDGER,
            )

    result = await db_session.execute(
        select(IssuanceTask).where(
            IssuanceTask.nest_id == nest.id,
            IssuanceTask.document_type == DocumentTypeEnum.LEDGER,
        )
    )
    saved = result.scalar_one()
    assert saved.status == TaskStatusEnum.FAILED
    assert saved.error_code == IssuanceErrorCodeEnum.DISPATCH_FAILED
    assert saved.celery_task_id is None


@pytest.mark.asyncio
async def test_request_issuance_raises_when_nest_not_found(
    db_session: AsyncSession,
) -> None:
    with pytest.raises(NestNotFoundException):
        await request_issuance(
            db=db_session,
            nest_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            doc_type=DocumentTypeEnum.REGISTRY,
        )


@pytest.mark.asyncio
async def test_request_issuance_checks_owner(db_session: AsyncSession) -> None:
    owner = await _create_user(db_session, "issuance-owner@example.com")
    other = await _create_user(db_session, "issuance-other@example.com")
    nest = await _create_nest(db_session, owner.id)

    with pytest.raises(NestPermissionException):
        await request_issuance(
            db=db_session,
            nest_id=nest.id,
            user_id=other.id,
            doc_type=DocumentTypeEnum.REGISTRY,
        )


@pytest.mark.asyncio
async def test_get_issuance_status_raises_when_task_not_found(
    db_session: AsyncSession,
) -> None:
    with pytest.raises(IssuanceTaskNotFoundException):
        await get_issuance_status(
            db=db_session,
            nest_id=uuid.uuid4(),
            task_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            doc_type=DocumentTypeEnum.REGISTRY,
        )


@pytest.mark.asyncio
async def test_get_issuance_status_raises_when_doc_type_mismatches(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session, "issuance-mismatch@example.com")
    nest = await _create_nest(db_session, user.id)

    issuance_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.PENDING,
    )
    db_session.add(issuance_task)
    await db_session.commit()

    with pytest.raises(IssuanceTaskNotFoundException):
        await get_issuance_status(
            db=db_session,
            nest_id=nest.id,
            task_id=issuance_task.id,
            user_id=user.id,
            doc_type=DocumentTypeEnum.LEDGER,
        )


@pytest.mark.asyncio
async def test_get_issuance_status_checks_owner(db_session: AsyncSession) -> None:
    owner = await _create_user(db_session, "issuance-status-owner@example.com")
    other = await _create_user(db_session, "issuance-status-other@example.com")
    nest = await _create_nest(db_session, owner.id)

    issuance_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.PENDING,
    )
    db_session.add(issuance_task)
    await db_session.commit()

    with pytest.raises(NestPermissionException):
        await get_issuance_status(
            db=db_session,
            nest_id=nest.id,
            task_id=issuance_task.id,
            user_id=other.id,
            doc_type=DocumentTypeEnum.REGISTRY,
        )


@pytest.mark.asyncio
async def test_get_issuance_status_returns_task_for_owner(
    db_session: AsyncSession,
) -> None:
    owner = await _create_user(db_session, "issuance-status-success@example.com")
    nest = await _create_nest(db_session, owner.id)

    issuance_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.LEDGER,
        status=TaskStatusEnum.SUCCESS,
    )
    db_session.add(issuance_task)
    await db_session.commit()

    found = await get_issuance_status(
        db=db_session,
        nest_id=nest.id,
        task_id=issuance_task.id,
        user_id=owner.id,
        doc_type=DocumentTypeEnum.LEDGER,
    )

    assert found.id == issuance_task.id
