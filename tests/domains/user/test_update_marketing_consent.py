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
    """마케팅 동의 변경 검증용 최소 유저 객체."""

    def __init__(
        self,
        marketing_agreed: bool = False,
        deleted_at: datetime | None = None,
    ) -> None:
        self.id = uuid.uuid4()
        self.email = "user@example.com"
        self.nickname = "둥지새"
        self.profile_url = None
        self.provider = "LOCAL"
        self.deleted_at = deleted_at
        self.created_at = datetime(2026, 1, 29, 0, 0, 0, tzinfo=timezone.utc)
        self.marketing_agreed = marketing_agreed


def _db_override(user):
    """
    Input:
        user: db.get 호출 시 반환할 유저 객체

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        update_marketing_consent 서비스가 호출하는 db.get()의 반환값을 제어합니다.
    """
    mock_db = AsyncMock()
    mock_db.get.return_value = user
    mock_db.commit = AsyncMock()

    async def _override():
        yield mock_db

    return _override, mock_db


def _redis_override():
    """
    Input: 없음

    Output:
        callable: get_cache_redis 오버라이드 함수

    Exception: 없음

    Description:
        토큰 블랙리스트 조회용 Redis 의존성을 AsyncMock으로 대체합니다.
    """
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None

    def _override():
        return mock_redis

    return _override


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_marketing_consent_agree(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        마케팅 동의(marketing_agreed=True)로 변경 요청 시 200 OK를 반환하는지 검증합니다.
    """
    user = _FakeUser(marketing_agreed=False)
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.patch(
        "/api/v1/users/me/marketing-consent",
        json={"marketing_agreed": True},
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_update_marketing_consent_withdraw(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        마케팅 철회(marketing_agreed=False)로 변경 요청 시 200 OK를 반환하는지 검증합니다.
    """
    user = _FakeUser(marketing_agreed=True)
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.patch(
        "/api/v1/users/me/marketing-consent",
        json={"marketing_agreed": False},
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_update_marketing_consent_same_value_noop(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        현재와 동일한 값으로 변경 요청 시에도 200 OK를 반환하는지 검증합니다.
        이미 동의한 상태에서 True로 재요청해도 정상 응답이어야 합니다.
    """
    user = _FakeUser(marketing_agreed=True)
    db_override, mock_db = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.patch(
        "/api/v1/users/me/marketing-consent",
        json={"marketing_agreed": True},
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_200_OK
    # 동일 값이면 DB commit이 호출되지 않아야 함
    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_marketing_consent_no_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        Authorization 헤더 없이 요청 시 401 Unauthorized를 반환하는지 검증합니다.
    """
    response = await client.patch(
        "/api/v1/users/me/marketing-consent",
        json={"marketing_agreed": True},
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_update_marketing_consent_withdrawn_user(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        탈퇴 처리된 계정(deleted_at 설정)으로 요청 시
        400 Bad Request를 반환하는지 검증합니다.
    """
    user = _FakeUser(deleted_at=datetime.now(timezone.utc))
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.patch(
        "/api/v1/users/me/marketing-consent",
        json={"marketing_agreed": True},
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_update_marketing_consent_user_not_found(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생

    Description:
        토큰은 유효하나 DB에 유저가 없을 때 404 Not Found를 반환하는지 검증합니다.
    """
    db_override, _ = _db_override(user=None)
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = _redis_override()

    access_token = create_access_token({"sub": str(uuid.uuid4())})
    response = await client.patch(
        "/api/v1/users/me/marketing-consent",
        json={"marketing_agreed": True},
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
