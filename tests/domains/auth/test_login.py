import uuid
import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock, MagicMock

from app.main import app
from app.db.session import get_db
from app.core.security import get_password_hash, create_refresh_token
from app.models.enums import ProviderEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


class _FakeUser:
    """로그인 검증용 최소 유저 객체."""

    def __init__(self, provider: ProviderEnum = ProviderEnum.LOCAL) -> None:
        self.id = uuid.uuid4()
        self.email = "login@example.com"
        self.password = get_password_hash("Password123!")
        self.provider = provider


def _db_override_for_login(user=None, has_nest: bool = False):
    """
    Input:
        user: scalar_one_or_none 첫 번째 호출 결과 (유저 조회)
        has_nest (bool): 두 번째 execute 호출 결과 (Nest 조회)

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        process_login 서비스가 순서대로 수행하는 두 번의 execute 호출을
        제어하기 위한 DB 의존성 오버라이드 팩토리입니다.
        - 첫 번째 execute: User 조회 (scalar_one_or_none)
        - 두 번째 execute: Nest 조회 (scalar_one_or_none)
    """
    mock_db = AsyncMock()

    result_user = MagicMock()
    result_user.scalar_one_or_none.return_value = user

    result_nest = MagicMock()
    result_nest.scalar_one_or_none.return_value = uuid.uuid4() if has_nest else None

    mock_db.execute.side_effect = [result_user, result_nest]

    async def _override():
        yield mock_db

    return _override


VALID_PAYLOAD = {
    "email": "login@example.com",
    "password": "Password123!",
}


# ---------------------------------------------------------------------------
# 로그인 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_success_with_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 "/"가 아닐 경우 발생

    Description:
        Nest가 존재하는 유저로 로그인 시 200 OK와 redirect_url="/"을 반환하는지 검증합니다.
    """
    user = _FakeUser()
    app.dependency_overrides[get_db] = _db_override_for_login(user=user, has_nest=True)

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "Bearer"
    assert data["redirect_url"] == "/"


@pytest.mark.asyncio
async def test_login_success_without_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우 발생

    Description:
        Nest가 없는 유저로 로그인 시 200 OK와 redirect_url="/profile/nests/new"를 반환하는지 검증합니다.
    """
    user = _FakeUser()
    app.dependency_overrides[get_db] = _db_override_for_login(user=user, has_nest=False)

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert data["redirect_url"] == "/profile/nests/new"


# ---------------------------------------------------------------------------
# 로그인 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_email_not_found(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        존재하지 않는 이메일로 로그인 시 401 Unauthorized를 반환하는지 확인합니다.
    """
    app.dependency_overrides[get_db] = _db_override_for_login(user=None)

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_login_wrong_password(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        올바른 이메일이지만 잘못된 비밀번호로 로그인 시 401 Unauthorized를 반환하는지 확인합니다.
    """
    user = _FakeUser()
    app.dependency_overrides[get_db] = _db_override_for_login(user=user)

    payload = {**VALID_PAYLOAD, "password": "WrongPassword123!"}
    response = await client.post("/api/v1/auth/login", json=payload)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_login_social_account(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        소셜 로그인 계정으로 로컬 로그인 시도 시 400 Bad Request를 반환하는지 확인합니다.
    """
    user = _FakeUser(provider=ProviderEnum.GOOGLE)
    app.dependency_overrides[get_db] = _db_override_for_login(user=user)

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# JWT 재발급 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_token_refresh_success(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 access_token이 없을 경우 발생

    Description:
        유효한 리프레시 토큰으로 재발급 요청 시 200 OK와 새로운 access_token을 반환하는지 검증합니다.
    """
    user_id = str(uuid.uuid4())
    refresh_token = create_refresh_token({"sub": user_id})

    response = await client.post(
        "/api/v1/auth/token/refresh", json={"refresh_token": refresh_token}
    )

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert "access_token" in data
    assert data["token_type"] == "Bearer"
    assert "expires_in" in data


@pytest.mark.asyncio
async def test_token_refresh_with_invalid_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        유효하지 않은 문자열로 재발급 요청 시 401 Unauthorized를 반환하는지 확인합니다.
    """
    response = await client.post(
        "/api/v1/auth/token/refresh", json={"refresh_token": "invalid.token.string"}
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_token_refresh_with_access_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        액세스 토큰을 리프레시 토큰 자리에 사용할 경우 401 Unauthorized를 반환하는지 확인합니다.
    """
    from app.core.security import create_access_token

    user_id = str(uuid.uuid4())
    access_token = create_access_token({"sub": user_id})

    response = await client.post(
        "/api/v1/auth/token/refresh", json={"refresh_token": access_token}
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
