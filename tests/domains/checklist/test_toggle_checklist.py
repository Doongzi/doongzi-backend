from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.domains.checklist.exceptions import ChecklistStatusNotFoundException
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.enums import ChecklistStatusEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

_SERVICE_PATH = (
    "app.domains.checklist.routers.checklist_router.toggle_checklist_item_service"
)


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


def _url(nest_id: uuid.UUID, status_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/checklist/{status_id}"


# ---------------------------------------------------------------------------
# 단위 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_toggle_checklist_returns_200(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드 또는 데이터 구조가 예상과 다를 경우

    Description:
        서비스가 정상 반환 시 200과 status_id, status를 응답하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    status_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = [(status_id, ChecklistStatusEnum.SUCCESS)]
        response = await client.patch(
            _url(nest_id, status_id),
            json={"status": "SUCCESS"},
            headers=_auth_headers(),
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["updated"] == [{"status_id": str(status_id), "status": "SUCCESS"}]
    mock_svc.assert_awaited_once()


@pytest.mark.asyncio
async def test_toggle_checklist_passes_correct_args_to_service(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 서비스 호출 인자가 예상과 다를 경우

    Description:
        라우터가 nest_id, status_id, user_id, status를 올바르게 서비스에 전달하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    user_id = uuid.uuid4()
    status_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = [(status_id, ChecklistStatusEnum.TODO)]
        await client.patch(
            _url(nest_id, status_id),
            json={"status": "TODO"},
            headers=_auth_headers(user_id),
        )

    _, kwargs = mock_svc.await_args
    assert kwargs["nest_id"] == nest_id
    assert kwargs["user_id"] == user_id
    assert kwargs["status_id"] == status_id
    assert kwargs["status"] == ChecklistStatusEnum.TODO


@pytest.mark.asyncio
async def test_toggle_checklist_returns_401_without_token(client: AsyncClient) -> None:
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
    response = await client.patch(
        _url(uuid.uuid4(), uuid.uuid4()),
        json={"status": "SUCCESS"},
    )

    assert response.status_code == 401
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_toggle_checklist_returns_404_when_nest_not_found(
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
        response = await client.patch(
            _url(uuid.uuid4(), uuid.uuid4()),
            json={"status": "SUCCESS"},
            headers=_auth_headers(),
        )

    assert response.status_code == 404
    assert response.json()["status"] == 404
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_toggle_checklist_returns_403_when_permission_denied(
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
        response = await client.patch(
            _url(uuid.uuid4(), uuid.uuid4()),
            json={"status": "SUCCESS"},
            headers=_auth_headers(),
        )

    assert response.status_code == 403
    assert response.json()["status"] == 403
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_toggle_checklist_returns_404_when_item_not_found(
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
        서비스가 ChecklistStatusNotFoundException을 raise하면 404를 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = ChecklistStatusNotFoundException()
        response = await client.patch(
            _url(uuid.uuid4(), uuid.uuid4()),
            json={"status": "SUCCESS"},
            headers=_auth_headers(),
        )

    assert response.status_code == 404
    assert response.json()["status"] == 404
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_toggle_checklist_returns_422_without_body(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드가 422가 아닌 경우

    Description:
        Request Body 없이 요청하면 422를 반환하는지 확인합니다.
    """
    response = await client.patch(
        _url(uuid.uuid4(), uuid.uuid4()),
        headers=_auth_headers(),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_toggle_checklist_cascade_returns_multiple_updated(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: updated 배열 크기 또는 내용이 예상과 다를 경우

    Description:
        서비스가 cascade로 여러 항목을 반환할 때 라우터가 전체 목록을 응답하는지 확인합니다.
        (예: REGISTRY_ISSUE SUCCESS → REGISTRY_ANALYZE, INSURANCE_CHECK_OTHERS 잠금 해제)
    """
    nest_id = uuid.uuid4()
    status_id = uuid.uuid4()
    dep_id_1 = uuid.uuid4()
    dep_id_2 = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = [
            (status_id, ChecklistStatusEnum.SUCCESS),
            (dep_id_1, ChecklistStatusEnum.TODO),
            (dep_id_2, ChecklistStatusEnum.TODO),
        ]
        response = await client.patch(
            _url(nest_id, status_id),
            json={"status": "SUCCESS"},
            headers=_auth_headers(),
        )

    assert response.status_code == 200
    updated = response.json()["data"]["updated"]
    assert len(updated) == 3
    assert {"status_id": str(status_id), "status": "SUCCESS"} in updated
    assert {"status_id": str(dep_id_1), "status": "TODO"} in updated
    assert {"status_id": str(dep_id_2), "status": "TODO"} in updated


@pytest.mark.asyncio
async def test_toggle_checklist_cascade_relock_returns_locked_deps(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: updated 배열에 LOCKED 항목이 없을 경우

    Description:
        서비스가 cascade 재잠금 결과를 반환할 때 라우터가 전체 목록을 응답하는지 확인합니다.
        (예: REGISTRY_ISSUE TODO 복원 → REGISTRY_ANALYZE, INSURANCE_CHECK_OTHERS 재잠금)
    """
    nest_id = uuid.uuid4()
    status_id = uuid.uuid4()
    dep_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = [
            (status_id, ChecklistStatusEnum.TODO),
            (dep_id, ChecklistStatusEnum.LOCKED),
        ]
        response = await client.patch(
            _url(nest_id, status_id),
            json={"status": "TODO"},
            headers=_auth_headers(),
        )

    assert response.status_code == 200
    updated = response.json()["data"]["updated"]
    assert len(updated) == 2
    assert {"status_id": str(dep_id), "status": "LOCKED"} in updated
