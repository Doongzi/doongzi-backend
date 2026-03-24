import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, create_refresh_token
from app.models.analysis import File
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


def _make_auth_headers(user_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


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


async def _create_nest(db_session: AsyncSession) -> tuple[User, Nest]:
    user = await _create_user(db_session, f"user-{uuid.uuid4().hex[:8]}@example.com")
    property_type = PropertyType(code=PropertyTypeEnum.APARTMENT, name="아파트")
    db_session.add(property_type)
    await db_session.flush()

    nest = Nest(
        user_id=user.id,
        type_id=property_type.id,
        address_road="서울특별시 금천구 디지털로12길 15",
        address_detail="101동 1001호",
        name="라우터 테스트 둥지",
        deposit=1000,
        rent=50,
        memo=None,
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return user, nest


@pytest.mark.asyncio
async def test_issue_registry_returns_202(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner, nest = await _create_nest(db_session)
    issuance_task_id = uuid.uuid4()

    mocked_task = SimpleNamespace(
        id=issuance_task_id,
        status=TaskStatusEnum.PENDING,
    )
    with patch(
        "app.domains.checklist.routers.analysis_router.request_issuance",
        return_value=mocked_task,
    ) as mock_request:
        response = await client_with_db.post(
            f"/api/v1/nests/{nest.id}/analysis/registry/issue",
            headers=_make_auth_headers(owner.id),
        )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["message"] == "Accepted"
    assert response.json()["data"] == {
        "task_id": str(issuance_task_id),
        "status": "PENDING",
    }
    mock_request.assert_awaited_once()
    assert mock_request.await_args.kwargs["nest_id"] == nest.id
    assert mock_request.await_args.kwargs["user_id"] == owner.id
    assert mock_request.await_args.kwargs["doc_type"] == DocumentTypeEnum.REGISTRY


@pytest.mark.asyncio
async def test_issue_registry_requires_auth(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    _, nest = await _create_nest(db_session)

    response = await client_with_db.post(
        f"/api/v1/nests/{nest.id}/analysis/registry/issue"
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_issue_ledger_returns_202(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner, nest = await _create_nest(db_session)
    issuance_task_id = uuid.uuid4()

    mocked_task = SimpleNamespace(
        id=issuance_task_id,
        status=TaskStatusEnum.PENDING,
    )
    with patch(
        "app.domains.checklist.routers.analysis_router.request_issuance",
        return_value=mocked_task,
    ) as mock_request:
        response = await client_with_db.post(
            f"/api/v1/nests/{nest.id}/analysis/ledger/issue",
            headers=_make_auth_headers(owner.id),
        )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["message"] == "Accepted"
    assert response.json()["data"] == {
        "task_id": str(issuance_task_id),
        "status": "PENDING",
    }
    mock_request.assert_awaited_once()
    assert mock_request.await_args.kwargs["nest_id"] == nest.id
    assert mock_request.await_args.kwargs["user_id"] == owner.id
    assert mock_request.await_args.kwargs["doc_type"] == DocumentTypeEnum.LEDGER


@pytest.mark.asyncio
async def test_issue_ledger_rejects_refresh_token(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner, nest = await _create_nest(db_session)
    refresh_token = create_refresh_token({"sub": str(owner.id)})

    response = await client_with_db.post(
        f"/api/v1/nests/{nest.id}/analysis/ledger/issue",
        headers={"Authorization": f"Bearer {refresh_token}"},
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_get_registry_issue_status_returns_presigned_url(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner, nest = await _create_nest(db_session)
    file_record = File(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.REGISTRY,
        s3_url="issuance/test/registry/file.pdf",
    )
    db_session.add(file_record)
    await db_session.flush()

    issuance_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.SUCCESS,
        file_id=file_record.id,
    )
    db_session.add(issuance_task)
    await db_session.commit()

    with patch(
        "app.domains.checklist.routers.analysis_router.generate_presigned_url",
        return_value="https://example.com/presigned.pdf",
    ) as mock_presigned:
        response = await client_with_db.get(
            f"/api/v1/nests/{nest.id}/analysis/registry/issue/{issuance_task.id}",
            headers=_make_auth_headers(owner.id),
        )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"] == {
        "task_id": str(issuance_task.id),
        "status": "SUCCESS",
        "file_url": "https://example.com/presigned.pdf",
        "error_code": None,
        "ocr_task_id": None,
    }
    mock_presigned.assert_called_once_with(file_record.s3_url)


@pytest.mark.asyncio
async def test_get_ledger_issue_status_returns_failure_info(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner, nest = await _create_nest(db_session)
    issuance_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.LEDGER,
        status=TaskStatusEnum.FAILED,
        error_code=IssuanceErrorCodeEnum.UNKNOWN,
    )
    db_session.add(issuance_task)
    await db_session.commit()

    response = await client_with_db.get(
        f"/api/v1/nests/{nest.id}/analysis/ledger/issue/{issuance_task.id}",
        headers=_make_auth_headers(owner.id),
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"] == {
        "task_id": str(issuance_task.id),
        "status": "FAILED",
        "file_url": None,
        "error_code": "UNKNOWN",
        "ocr_task_id": None,
    }


@pytest.mark.asyncio
async def test_get_issue_status_rejects_mismatched_document_type(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner, nest = await _create_nest(db_session)
    issuance_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.SUCCESS,
    )
    db_session.add(issuance_task)
    await db_session.commit()

    response = await client_with_db.get(
        f"/api/v1/nests/{nest.id}/analysis/ledger/issue/{issuance_task.id}",
        headers=_make_auth_headers(owner.id),
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_get_registry_issue_status_rejects_non_owner(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    _, nest = await _create_nest(db_session)
    other = await _create_user(db_session, f"other-{uuid.uuid4().hex[:8]}@example.com")

    issuance_task = IssuanceTask(
        nest_id=nest.id,
        document_type=DocumentTypeEnum.REGISTRY,
        status=TaskStatusEnum.PENDING,
    )
    db_session.add(issuance_task)
    await db_session.commit()

    response = await client_with_db.get(
        f"/api/v1/nests/{nest.id}/analysis/registry/issue/{issuance_task.id}",
        headers=_make_auth_headers(other.id),
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert response.json()["data"] is None
