from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.domains.checklist.schemas import ChecklistProgressData, StageProgressData
from app.domains.nest.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)
from app.models.enums import StageEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

_SERVICE_PATH = (
    "app.domains.checklist.routers.checklist_router.get_checklist_progress_service"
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


def _url(nest_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/checklist/progress"


def _fake_progress(
    total: int = 30,
    checked: int = 12,
    progress_percent: int = 40,
) -> ChecklistProgressData:
    """
    Input:
        total (int): 전체 항목 수 (기본값: 30)
        checked (int): 완료 항목 수 (기본값: 12)
        progress_percent (int): 진행률 (기본값: 40)

    Output:
        ChecklistProgressData: 테스트용 진행률 데이터

    Exception:
        없음

    Description:
        라우터 단위 테스트에서 서비스 반환값으로 사용할 더미 ChecklistProgressData를 생성합니다.
    """
    return ChecklistProgressData(
        total=total,
        checked=checked,
        progress_percent=progress_percent,
        by_stage=[
            StageProgressData(
                stage=StageEnum.PRE, total=15, checked=8, progress_percent=53
            ),
            StageProgressData(
                stage=StageEnum.CONTRACT, total=10, checked=3, progress_percent=30
            ),
            StageProgressData(
                stage=StageEnum.POST, total=5, checked=1, progress_percent=20
            ),
        ],
    )


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_checklist_progress_returns_200(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드 또는 데이터 구조가 예상과 다를 경우

    Description:
        서비스가 정상 반환 시 200과 진행률 데이터를 응답하는지 확인합니다.
    """
    nest_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = _fake_progress()
        response = await client.get(_url(nest_id), headers=_auth_headers())

    assert response.status_code == 200
    data = response.json()["data"]
    assert "total" in data
    assert "checked" in data
    assert "progress_percent" in data
    assert "by_stage" in data
    mock_svc.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_checklist_progress_passes_correct_args(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 서비스 호출 인자가 예상과 다를 경우

    Description:
        라우터가 nestId, user_id, stage를 올바르게 서비스에 전달하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    user_id = uuid.uuid4()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = _fake_progress()
        await client.get(
            _url(nest_id) + "?stage=PRE",
            headers=_auth_headers(user_id),
        )

    _, kwargs = mock_svc.await_args
    assert kwargs["nest_id"] == nest_id
    assert kwargs["user_id"] == user_id
    assert kwargs["stage"] == StageEnum.PRE


@pytest.mark.asyncio
async def test_get_checklist_progress_passes_none_stage_when_omitted(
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
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = _fake_progress()
        await client.get(_url(uuid.uuid4()), headers=_auth_headers())

    _, kwargs = mock_svc.await_args
    assert kwargs["stage"] is None


@pytest.mark.asyncio
async def test_get_checklist_progress_returns_404_when_nest_not_found(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드가 404가 아닌 경우

    Description:
        서비스가 NestNotFoundException을 raise하면 404를 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestNotFoundException()
        response = await client.get(_url(uuid.uuid4()), headers=_auth_headers())

    assert response.status_code == 404
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_get_checklist_progress_returns_403_when_permission_denied(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): Redis 의존성이 교체된 HTTP 테스트 클라이언트

    Output:
        없음

    Exception:
        AssertionError: 응답 코드가 403이 아닌 경우

    Description:
        서비스가 NestPermissionException을 raise하면 403을 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestPermissionException()
        response = await client.get(_url(uuid.uuid4()), headers=_auth_headers())

    assert response.status_code == 403
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_get_checklist_progress_returns_401_without_token(
    client: AsyncClient,
) -> None:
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
async def test_get_checklist_progress_returns_422_for_invalid_stage(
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
