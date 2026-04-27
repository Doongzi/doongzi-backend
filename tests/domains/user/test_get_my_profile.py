import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.core.redis import get_cache_redis
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app


# ---------------------------------------------------------------------------
# 픽스처
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """
    실제 Redis 연결 없이 동작하는 단위 테스트용 HTTP 클라이언트 픽스처.

    Input: 없음

    Output:
        AsyncClient: FastAPI 앱에 직접 연결된 비동기 HTTP 테스트 클라이언트

    Exception: 없음

    Description:
        단위 테스트에서 Redis/DB 의존성을 각 테스트에서 직접 모킹합니다.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


class _FakeUser:
    """내정보 조회 검증용 최소 유저 객체."""

    def __init__(
        self,
        profile_url: str | None = None,
        deleted_at: datetime | None = None,
    ) -> None:
        self.id = uuid.uuid4()
        self.email = "user@example.com"
        self.nickname = "둥지새"
        self.profile_url = profile_url
        self.provider = "LOCAL"
        self.deleted_at = deleted_at
        self.created_at = datetime(2026, 1, 29, 0, 0, 0, tzinfo=timezone.utc)
        self.marketing_agreed = False


def _db_override(user):
    """
    get_user_profile 서비스가 호출하는 db.get(User, user_id)을 모킹하는 DB 의존성 팩토리.

    Input:
        user: db.get 호출 시 반환할 유저 객체 (None이면 유저 없음 시뮬레이션)

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        get_user_profile이 호출하는 db.get()의 반환값을 제어합니다.
    """
    mock_db = AsyncMock()
    mock_db.get.return_value = user

    async def _override():
        yield mock_db

    return _override, mock_db


def _redis_override():
    """
    Redis 의존성을 모킹하는 팩토리.

    Input: 없음

    Output:
        callable: get_cache_redis 오버라이드 함수

    Exception: 없음
    """
    mock_redis = AsyncMock()

    def _override():
        return mock_redis

    return _override


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_my_profile_success(client: AsyncClient) -> None:
    """
    정상 토큰으로 내정보 조회 시 200 OK와 올바른 응답 바디를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 응답 필드가 예상과 다를 경우 발생

    Description:
        유저 객체를 DB mock으로 주입하고, 응답의 user_id·email·nickname·profile_url·created_at
        필드가 유저 정보와 일치하는지 검증합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert data["user_id"] == str(user.id)
    assert data["email"] == user.email
    assert data["nickname"] == user.nickname
    assert data["profile_url"] == user.profile_url
    assert "created_at" in data


@pytest.mark.asyncio
async def test_get_my_profile_with_profile_url(client: AsyncClient) -> None:
    """
    profile_url이 있는 유저 조회 시 해당 URL이 응답에 포함되는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: profile_url이 응답에 없거나 다를 경우 발생

    Description:
        profile_url이 null이 아닌 경우에도 정상 직렬화되는지 확인합니다.
    """
    user = _FakeUser(profile_url="https://example.com/profile.jpg")
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"]["profile_url"] == "https://example.com/profile.jpg"


@pytest.mark.asyncio
async def test_get_my_profile_null_profile_url(client: AsyncClient) -> None:
    """
    profile_url이 없는 유저 조회 시 null로 반환되는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: profile_url이 null이 아닐 경우 발생

    Description:
        profile_url 필드가 Optional이므로 None일 때 null로 직렬화되어야 합니다.
    """
    user = _FakeUser(profile_url=None)
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"]["profile_url"] is None


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_my_profile_no_token(client: AsyncClient) -> None:
    """
    Authorization 헤더 없이 요청 시 401 Unauthorized를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        인증 토큰 없이 접근 시 MissingTokenException(401)이 발생해야 합니다.
    """
    response = await client.get("/api/v1/users/me")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_get_my_profile_invalid_token(client: AsyncClient) -> None:
    """
    잘못된 토큰으로 요청 시 401 Unauthorized를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        위변조된 토큰으로 접근 시 InvalidTokenException(401)이 발생해야 합니다.
    """
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": "Bearer invalid.token.value"},
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_get_my_profile_user_not_found(client: AsyncClient) -> None:
    """
    토큰은 유효하나 DB에 유저가 없을 때 404 Not Found를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생

    Description:
        db.get()이 None을 반환하면 UserNotFoundException(404)이 발생해야 합니다.
    """
    db_override, _ = _db_override(user=None)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(uuid.uuid4())})
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_get_my_profile_response_schema(client: AsyncClient) -> None:
    """
    응답이 BaseResponse 래퍼 스키마(status, message, data)를 포함하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 구조가 명세와 다를 경우 발생

    Description:
        모든 엔드포인트는 {"status": int, "message": str, "data": ...} 형식을 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    body = response.json()
    assert "status" in body
    assert "message" in body
    assert "data" in body
    assert body["status"] == status.HTTP_200_OK

    data = body["data"]
    assert set(data.keys()) == {
        "user_id",
        "email",
        "nickname",
        "profile_url",
        "provider",
        "created_at",
        "marketing_agreed",
    }


@pytest.mark.asyncio
async def test_get_my_profile_withdrawn_user(client: AsyncClient) -> None:
    """
    탈퇴한 유저로 내정보 조회 시 400 Bad Request를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        deleted_at이 설정된 유저로 요청 시 AlreadyWithdrawnException(400)이 발생해야 합니다.
    """
    user = _FakeUser(deleted_at=datetime.now(timezone.utc))
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
