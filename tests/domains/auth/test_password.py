import uuid
import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock, MagicMock

from app.main import app
from app.db.session import get_db
from app.core.redis import get_redis
from app.core.security import get_password_hash
from app.models.enums import ProviderEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


class _FakeUser:
    """비밀번호 재설정용 최소 유저 객체."""

    def __init__(self) -> None:
        self.id = uuid.uuid4()
        self.email = "reset@example.com"
        self.password = get_password_hash("OldPassword123!")
        self.provider = ProviderEnum.LOCAL


def _db_override(user=None):
    """
    Input:
        user: scalar_one_or_none 반환값 (유저 조회)

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        reset_password_by_token 서비스가 수행하는 단일 execute 호출을
        제어하기 위한 DB 의존성 오버라이드 팩토리입니다.
    """
    mock_db = AsyncMock()

    result_user = MagicMock()
    result_user.scalar_one_or_none.return_value = user

    mock_db.execute.return_value = result_user

    async def _override():
        yield mock_db

    return _override


def _redis_override(stored_token: str | None = None):
    """
    Input:
        stored_token (str | None): redis.get 호출 시 반환할 저장된 토큰값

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


VALID_TOKEN = str(uuid.uuid4())
VALID_PAYLOAD = {
    "email": "reset@example.com",
    "token": VALID_TOKEN,
    "new_password": "NewPassword123!",
}


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_password_reset_success(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 password_updated가 True가 아닐 경우 발생

    Description:
        유효한 토큰과 새 비밀번호로 재설정 요청 시 200 OK와 password_updated=True를 반환하는지 검증합니다.
        Redis에서 토큰이 삭제(delete) 호출되는지도 확인합니다.
    """
    user = _FakeUser()
    redis_override, mock_redis = _redis_override(stored_token=VALID_TOKEN)
    app.dependency_overrides[get_db] = _db_override(user=user)
    app.dependency_overrides[get_redis] = redis_override

    response = await client.post("/api/v1/auth/password/reset", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"]["password_updated"] is True

    # 토큰이 Redis에서 삭제되었는지 검증
    mock_redis.delete.assert_called_once_with(
        f"auth:password_reset:{VALID_PAYLOAD['email']}"
    )


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_password_reset_token_not_found(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생

    Description:
        Redis에 토큰이 존재하지 않을 때 404 Not Found를 반환하는지 확인합니다.
    """
    redis_override, _ = _redis_override(stored_token=None)
    app.dependency_overrides[get_redis] = redis_override

    response = await client.post("/api/v1/auth/password/reset", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_password_reset_token_mismatch(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        Redis에 저장된 토큰과 요청 토큰이 일치하지 않을 때 401 Unauthorized를 반환하는지 확인합니다.
    """
    redis_override, _ = _redis_override(stored_token="different-token-value")
    app.dependency_overrides[get_redis] = redis_override

    response = await client.post("/api/v1/auth/password/reset", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_password_reset_invalid_password_format(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422가 아닐 경우 발생

    Description:
        새 비밀번호가 형식 규칙(영문/숫자/특수문자 혼합 10자 이상)을 위반할 때
        422 Unprocessable Entity를 반환하는지 확인합니다.
    """
    payload = {**VALID_PAYLOAD, "new_password": "short"}
    response = await client.post("/api/v1/auth/password/reset", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_password_reset_password_missing_special_char(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422가 아닐 경우 발생

    Description:
        특수문자가 없는 비밀번호로 요청 시 422 Unprocessable Entity를 반환하는지 확인합니다.
    """
    payload = {**VALID_PAYLOAD, "new_password": "NoSpecialChar123"}
    response = await client.post("/api/v1/auth/password/reset", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
