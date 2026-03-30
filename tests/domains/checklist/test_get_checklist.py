from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.domains.nest.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)
from app.models.enums import PriorityEnum, StageEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

_SERVICE_PATH = "app.domains.checklist.routers.checklist_router.get_checklist_for_nest"


def _auth_headers(user_id: uuid.UUID | None = None) -> dict[str, str]:
    """
    Input:
        user_id (uuid.UUID | None): 토큰을 발급할 사용자 ID (None이면 임의 UUID 사용)

    Output:
        dict[str, str]: Authorization Bearer 헤더

    Exception:
        없음

    Description:
        테스트용 access token을 생성하여 Authorization 헤더로 반환합니다.
    """
    token = create_access_token({"sub": str(user_id or uuid.uuid4())})
    return {"Authorization": f"Bearer {token}"}


def _url(nest_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/checklist"


def _fake_status(is_checked: bool = False) -> MagicMock:
    """
    Input:
        is_checked (bool): 체크 여부 (기본값: False)

    Output:
        MagicMock: ChecklistStatus ORM 객체를 모방하는 Mock 객체

    Exception:
        없음

    Description:
        ChecklistStatusData.model_validate(from_attributes=True)가 읽을 수 있도록
        필요한 속성을 갖춘 MagicMock을 반환합니다.
    """
    item = MagicMock()
    item.id = 1
    item.stage = StageEnum.PRE
    item.title = "테스트 항목"
    item.content = {"text": "테스트 항목"}
    item.priority = PriorityEnum.REQUIRED

    status = MagicMock()
    status.id = uuid.uuid4()
    status.item_id = item.id
    status.is_checked = is_checked
    status.item = item
    return status


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_checklist_returns_200(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드 또는 데이터 구조가 예상과 다를 경우

    Description:
        서비스가 정상 반환 시 200과 항목 목록을 응답하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    fake_statuses = [_fake_status(), _fake_status(is_checked=True)]

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_statuses
        response = await client.get(_url(nest_id), headers=_auth_headers())

    assert response.status_code == 200
    assert len(response.json()["data"]) == 2
    mock_svc.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_checklist_passes_correct_ids_to_service(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 서비스 호출 인자가 예상과 다를 경우

    Description:
        라우터가 nestId와 user_id를 올바르게 서비스에 전달하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    user_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = []
        await client.get(_url(nest_id), headers=_auth_headers(user_id))

    _, kwargs = mock_svc.await_args
    assert kwargs["nest_id"] == nest_id
    assert kwargs["user_id"] == user_id


@pytest.mark.asyncio
async def test_get_checklist_returns_404_when_nest_not_found(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드 또는 메시지가 예상과 다를 경우

    Description:
        서비스가 NestNotFoundException을 raise하면 404를 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestNotFoundException()
        response = await client.get(_url(uuid.uuid4()), headers=_auth_headers())

    assert response.status_code == 404
    assert response.json()["status"] == 404
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_get_checklist_returns_403_when_permission_denied(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드 또는 메시지가 예상과 다를 경우

    Description:
        서비스가 NestPermissionException을 raise하면 403을 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestPermissionException()
        response = await client.get(_url(uuid.uuid4()), headers=_auth_headers())

    assert response.status_code == 403
    assert response.json()["status"] == 403
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_get_checklist_returns_401_without_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드가 401이 아닌 경우

    Description:
        Authorization 헤더 없이 요청하면 401을 반환하는지 확인합니다.
    """
    response = await client.get(_url(uuid.uuid4()))

    assert response.status_code == 401
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_get_checklist_passes_stage_to_service(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 서비스 호출 시 stage 인자가 예상과 다를 경우

    Description:
        ?stage=PRE 쿼리 파라미터가 서비스에 올바르게 전달되는지 확인합니다.
    """
    nest_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = []
        await client.get(
            _url(nest_id) + "?stage=PRE",
            headers=_auth_headers(),
        )

    _, kwargs = mock_svc.await_args
    assert kwargs["stage"] == StageEnum.PRE


@pytest.mark.asyncio
async def test_get_checklist_passes_none_stage_when_omitted(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: stage 인자가 None이 아닌 경우

    Description:
        stage 쿼리 파라미터를 생략하면 서비스에 stage=None이 전달되는지 확인합니다.
    """
    nest_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = []
        await client.get(_url(nest_id), headers=_auth_headers())

    _, kwargs = mock_svc.await_args
    assert kwargs["stage"] is None


@pytest.mark.asyncio
async def test_get_checklist_returns_422_for_invalid_stage(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드가 422가 아닌 경우

    Description:
        유효하지 않은 stage 값을 전달하면 422를 반환하는지 확인합니다.
    """
    response = await client.get(
        _url(uuid.uuid4()) + "?stage=INVALID",
        headers=_auth_headers(),
    )

    assert response.status_code == 422
