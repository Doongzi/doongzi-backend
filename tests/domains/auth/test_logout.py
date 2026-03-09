import uuid
import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock

from app.main import app
from app.core.redis import get_redis
from app.core.security import create_access_token, create_refresh_token


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


def _make_auth_headers(user_id: str) -> dict:
    """
    Input:
        user_id (str): 토큰에 담을 유저 UUID 문자열

    Output:
        dict: Authorization Bearer 헤더

    Exception: 없음

    Description:
        유효한 액세스 토큰을 생성하여 Authorization 헤더 딕셔너리로 반환합니다.
    """
    token = create_access_token({"sub": user_id})
    return {"Authorization": f"Bearer {token}"}


def _redis_override(stored_token: str | None = None):
    """
    Input:
        stored_token (str | None): redis.get 호출 시 반환할 값

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        Redis 의존성을 AsyncMock으로 교체하는 팩토리입니다.
    """
    mock_redis = AsyncMock()
    mock_redis.get.return_value = stored_token
    mock_redis.delete.return_value = 1

    def _override():
        return mock_redis

    return _override, mock_redis


# ---------------------------------------------------------------------------
# 단위 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_logout_success(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 logged_out이 True가 아닐 경우 발생

    Description:
        유효한 액세스 토큰으로 로그아웃 시 200 OK와 logged_out=True를 반환하고,
        Redis에서 리프레시 토큰 삭제(delete) 호출이 이루어지는지 검증합니다.
    """
    user_id = str(uuid.uuid4())
    redis_override, mock_redis = _redis_override()
    app.dependency_overrides[get_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/logout",
        headers=_make_auth_headers(user_id),
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"]["logged_out"] is True

    # Redis에서 해당 유저의 리프레시 토큰 삭제 호출 검증
    mock_redis.delete.assert_called_once_with(f"auth:refresh_token:{user_id}")


@pytest.mark.asyncio
async def test_logout_without_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 403이 아닐 경우 발생

    Description:
        Authorization 헤더 없이 로그아웃 요청 시 401을 반환하는지 확인합니다.
    """
    response = await client.post("/api/v1/auth/logout")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_logout_with_refresh_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        리프레시 토큰을 Authorization 헤더에 전달하면 401을 반환하는지 확인합니다.
    """
    user_id = str(uuid.uuid4())
    refresh_token = create_refresh_token({"sub": user_id})

    response = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {refresh_token}"},
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_logout_idempotent(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        이미 로그아웃된 유저(Redis에 키 없음)가 다시 로그아웃 요청해도
        200 OK를 반환하는지 확인합니다. (멱등성 검증)
    """
    user_id = str(uuid.uuid4())
    redis_override, _ = _redis_override(stored_token=None)
    app.dependency_overrides[get_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/logout",
        headers=_make_auth_headers(user_id),
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"]["logged_out"] is True
