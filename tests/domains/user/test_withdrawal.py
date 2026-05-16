import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import status
from httpx import AsyncClient, ASGITransport

from app.core.redis import get_cache_redis
from app.core.security import create_access_token, get_password_hash
from app.db.session import get_db
from app.main import app
from app.models.enums import ProviderEnum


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
        conftest의 client 픽스처는 실제 Redis를 요구하므로, 단위 테스트에서는
        Redis 의존 없이 동작하는 이 픽스처를 사용합니다.
        각 테스트는 app.dependency_overrides로 Redis를 직접 모킹합니다.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


class _FakeUser:
    """탈퇴 검증용 최소 유저 객체."""

    def __init__(
        self,
        provider: ProviderEnum = ProviderEnum.LOCAL,
        deleted_at: datetime | None = None,
    ) -> None:
        self.id = uuid.uuid4()
        self.email = "user@example.com"
        self.password = (
            get_password_hash("Password123!")
            if provider == ProviderEnum.LOCAL
            else None
        )
        self.nickname = "테스트유저"
        self.provider = provider
        self.social_id = "social-id-123" if provider != ProviderEnum.LOCAL else None
        self.deleted_at = deleted_at


def _db_override_for_withdrawal(user):
    """
    탈퇴 서비스가 호출하는 db.get(User, user_id)을 모킹하는 DB 의존성 팩토리.

    Input:
        user: db.get 호출 시 반환할 유저 객체

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        process_withdrawal 서비스가 호출하는 db.get()을 제어합니다.
    """
    mock_db = AsyncMock()
    mock_db.get.return_value = user

    async def _override():
        yield mock_db

    return _override, mock_db


def _db_override_for_login(user=None, has_nest: bool = False):
    """
    process_login이 수행하는 두 번의 db.execute() 호출을 모킹하는 DB 의존성 팩토리.

    Input:
        user: 첫 번째 execute (User 조회) 결과
        has_nest (bool): 두 번째 execute (Nest 조회) 결과

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        탈퇴 계정 로컬 로그인 차단 검증을 위해 사용합니다.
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


def _db_override_for_social_login(user=None):
    """
    _register_or_login_social_user가 수행하는 db.execute() 호출을 모킹하는 DB 의존성 팩토리.

    Input:
        user: execute (User 조회) 결과

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        탈퇴 계정 소셜 로그인 차단 검증을 위해 사용합니다.
    """
    mock_db = AsyncMock()

    result_user = MagicMock()
    result_user.scalar_one_or_none.return_value = user

    result_nest = MagicMock()
    result_nest.scalar_one_or_none.return_value = None

    mock_db.execute.side_effect = [result_user, result_nest]

    async def _override():
        yield mock_db

    return _override


def _redis_override():
    """
    탈퇴 서비스가 호출하는 Redis 의존성을 모킹하는 팩토리.

    Input: 없음

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        redis.delete 호출 검증에 사용합니다.
    """
    mock_redis = AsyncMock()
    mock_redis.delete.return_value = 1
    mock_redis.set.return_value = True

    def _override():
        return mock_redis

    return _override, mock_redis


def _patch_revoke_api(target: str, method: str = "post"):
    """
    소셜 Revoke API httpx 호출을 모킹하는 컨텍스트 매니저 팩토리.

    Input:
        target (str): patch 대상 경로 ("app.domains.user.service.httpx.AsyncClient")
        method (str): HTTP 메서드 ("post" | "get")

    Output:
        patch: httpx.AsyncClient를 모킹하는 컨텍스트 매니저

    Exception: 없음

    Description:
        _revoke_kakao (POST), _revoke_naver (GET) 호출을 모킹합니다.
    """
    mock_response = MagicMock()
    mock_response.status_code = 200

    mock_client = AsyncMock()
    setattr(mock_client, method, AsyncMock(return_value=mock_response))
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    return patch(target, return_value=mock_client), mock_client


# ---------------------------------------------------------------------------
# 탈퇴 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_withdrawal_success_local(client: AsyncClient) -> None:
    """
    LOCAL 유저 탈퇴 성공 시 200 OK와 is_deleted=True를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나,
                        DB Soft Delete(deleted_at, email, nickname, commit) 또는
                        Redis delete 호출이 예상과 다를 경우 발생

    Description:
        LOCAL 프로바이더는 소셜 Revoke 없이 DB Soft Delete와 Redis 삭제만 수행합니다.
    """
    user = _FakeUser(provider=ProviderEnum.LOCAL)
    db_override, mock_db = _db_override_for_withdrawal(user)
    redis_override, mock_redis = _redis_override()

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.delete(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_200_OK

    # DB Soft Delete 검증
    assert user.deleted_at is not None
    assert user.email is None
    assert user.nickname == f"탈퇴한유저#{str(user.id)[:8]}"
    mock_db.commit.assert_called_once()

    # Redis refresh_token 삭제 검증
    mock_redis.delete.assert_called_once_with(f"auth:refresh_token:{user.id}")


@pytest.mark.asyncio
async def test_withdrawal_success_kakao(client: AsyncClient) -> None:
    """
    KAKAO 유저 탈퇴 성공 시 200 OK를 반환하고 카카오 Revoke API가 호출되는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 Revoke API 호출이 없을 경우 발생

    Description:
        KAKAO 프로바이더는 social_access_token을 Bearer 헤더로 카카오 unlink API를 호출합니다.
    """
    user = _FakeUser(provider=ProviderEnum.KAKAO)
    db_override, _ = _db_override_for_withdrawal(user)
    redis_override, _ = _redis_override()

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    access_token = create_access_token({"sub": str(user.id)})
    kakao_access_token = "kakao-access-token-abc"

    patch_ctx, mock_client = _patch_revoke_api(
        "app.domains.user.service.httpx.AsyncClient", method="post"
    )
    with patch_ctx:
        response = await client.request(
            "DELETE",
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"social_access_token": kakao_access_token},
        )

    assert response.status_code == status.HTTP_200_OK

    # 카카오 Revoke API 호출 검증
    mock_client.post.assert_called_once()
    call_kwargs = mock_client.post.call_args
    assert call_kwargs.args[0] == "https://kapi.kakao.com/v1/user/unlink"
    assert (
        call_kwargs.kwargs["headers"]["Authorization"] == f"Bearer {kakao_access_token}"
    )


@pytest.mark.asyncio
async def test_withdrawal_success_naver(client: AsyncClient) -> None:
    """
    NAVER 유저 탈퇴 성공 시 200 OK를 반환하고 네이버 Revoke API가 호출되는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 Revoke API 호출이 없을 경우 발생

    Description:
        NAVER 프로바이더는 social_access_token을 네이버 토큰 삭제 API에 전달합니다.
    """
    user = _FakeUser(provider=ProviderEnum.NAVER)
    db_override, _ = _db_override_for_withdrawal(user)
    redis_override, _ = _redis_override()

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    access_token = create_access_token({"sub": str(user.id)})
    naver_access_token = "naver-access-token-xyz"

    patch_ctx, mock_client = _patch_revoke_api(
        "app.domains.user.service.httpx.AsyncClient", method="get"
    )
    with patch_ctx:
        response = await client.request(
            "DELETE",
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"social_access_token": naver_access_token},
        )

    assert response.status_code == status.HTTP_200_OK

    # 네이버 Revoke API 호출 검증
    mock_client.get.assert_called_once()
    call_kwargs = mock_client.get.call_args
    assert call_kwargs.args[0] == "https://nid.naver.com/oauth2.0/token"
    assert call_kwargs.kwargs["params"]["access_token"] == naver_access_token
    assert call_kwargs.kwargs["params"]["grant_type"] == "delete"


@pytest.mark.asyncio
async def test_withdrawal_success_google(client: AsyncClient) -> None:
    """
    GOOGLE 유저 탈퇴 성공 시 200 OK를 반환하고 백엔드 Revoke API가 호출되지 않는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우, 또는 httpx.AsyncClient가 호출된 경우 발생

    Description:
        GOOGLE 프로바이더의 Revoke는 프론트엔드 책임이므로 백엔드에서 httpx 호출이 없습니다.
        mock_http.assert_not_called()로 httpx.AsyncClient 인스턴스화 여부를 검증합니다.
    """
    user = _FakeUser(provider=ProviderEnum.GOOGLE)
    db_override, _ = _db_override_for_withdrawal(user)
    redis_override, _ = _redis_override()

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    access_token = create_access_token({"sub": str(user.id)})

    with patch("app.domains.user.service.httpx.AsyncClient") as mock_http:
        response = await client.delete(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        mock_http.assert_not_called()

    assert response.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# 탈퇴 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_withdrawal_no_token(client: AsyncClient) -> None:
    """
    Authorization 헤더 없이 탈퇴 요청 시 401 Unauthorized를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        인증 토큰 없이 접근 시 MissingTokenException(401)이 발생해야 합니다.
    """
    response = await client.delete("/api/v1/users/me")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_withdrawal_already_withdrawn(client: AsyncClient) -> None:
    """
    이미 탈퇴한 계정으로 탈퇴 요청 시 400 Bad Request를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        deleted_at이 이미 설정된 유저로 요청 시 AlreadyWithdrawnException(400)이 발생해야 합니다.
    """
    user = _FakeUser(deleted_at=datetime.now(timezone.utc))
    db_override, _ = _db_override_for_withdrawal(user)
    redis_override, _ = _redis_override()

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    access_token = create_access_token({"sub": str(user.id)})
    response = await client.delete(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# 소셜 Revoke 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_withdrawal_kakao_without_access_token_still_succeeds(
    client: AsyncClient,
) -> None:
    """
    KAKAO 유저가 social_access_token 없이 탈퇴 시 Revoke 생략 후 200 OK를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우, 또는 httpx.AsyncClient가 호출된 경우 발생

    Description:
        social_access_token이 없으면 Revoke를 건너뛰고 탈퇴는 정상 완료됩니다.
        mock_http.assert_not_called()로 httpx.AsyncClient가 인스턴스화되지 않았음을 검증합니다.
    """
    user = _FakeUser(provider=ProviderEnum.KAKAO)
    db_override, _ = _db_override_for_withdrawal(user)
    redis_override, _ = _redis_override()

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    access_token = create_access_token({"sub": str(user.id)})

    with patch("app.domains.user.service.httpx.AsyncClient") as mock_http:
        response = await client.delete(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {access_token}"},
            # social_access_token 미포함
        )
        mock_http.assert_not_called()

    assert response.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_withdrawal_oauth_revoke_failure_still_succeeds(
    client: AsyncClient,
) -> None:
    """
    소셜 Revoke API 호출 실패 시에도 탈퇴 처리가 성공(200 OK)하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        Revoke는 best-effort 처리입니다. httpx 예외가 발생해도 탈퇴는 정상 완료되어야 합니다.
    """
    user = _FakeUser(provider=ProviderEnum.KAKAO)
    db_override, _ = _db_override_for_withdrawal(user)
    redis_override, _ = _redis_override()

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    access_token = create_access_token({"sub": str(user.id)})

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(side_effect=Exception("카카오 API 장애"))
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with patch("app.domains.user.service.httpx.AsyncClient", return_value=mock_client):
        response = await client.request(
            "DELETE",
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {access_token}"},
            json={"social_access_token": "some-token"},
        )

    assert response.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# 탈퇴 계정 로그인 차단 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_blocked_for_withdrawn_local_user(client: AsyncClient) -> None:
    """
    탈퇴한 LOCAL 계정으로 로컬 로그인 시도 시 400 Bad Request를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        단위 테스트에서는 Mock DB가 email을 유지한 채 deleted_at이 설정된 유저를 반환합니다.
        이 경로(email 조회 성공 → deleted_at 체크)는 이메일 마스킹이 누락된 데이터 불일치
        상황에 대한 defense-in-depth 동작을 검증합니다.
        실제 탈퇴 후에는 email=None으로 이메일 조회 자체가 실패하여 InvalidCredentialsException(401)이 반환됩니다.
    """
    withdrawn_user = _FakeUser(
        provider=ProviderEnum.LOCAL,
        deleted_at=datetime.now(timezone.utc),
    )
    app.dependency_overrides[get_db] = _db_override_for_login(user=withdrawn_user)

    response = await client.post(
        "/api/v1/auth/login",
        json={"email": withdrawn_user.email, "password": "Password123!"},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_login_blocked_for_withdrawn_kakao_user(client: AsyncClient) -> None:
    """
    탈퇴한 KAKAO 계정으로 소셜 로그인 시도 시 400 Bad Request를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        _register_or_login_social_user에서 deleted_at IS NOT NULL 체크 후
        AlreadyWithdrawnException(400)이 발생해야 합니다.
        카카오 JWKS 검증은 patch로 우회합니다.
    """
    withdrawn_user = _FakeUser(
        provider=ProviderEnum.KAKAO,
        deleted_at=datetime.now(timezone.utc),
    )
    app.dependency_overrides[get_db] = _db_override_for_social_login(
        user=withdrawn_user
    )
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_cache_redis] = redis_override

    fake_idinfo = {
        "email": withdrawn_user.email,
        "sub": withdrawn_user.social_id,
        "nickname": "탈퇴유저",
        "picture": None,
        "nonce": "withdrawn-kakao-nonce",
    }

    with patch("app.domains.auth.service.PyJWKClient") as mock_jwks_client_cls:
        mock_jwks_client = MagicMock()
        mock_signing_key = MagicMock()
        mock_jwks_client.get_signing_key_from_jwt.return_value = mock_signing_key
        mock_jwks_client_cls.return_value = mock_jwks_client

        with patch("app.domains.auth.service.jwt.decode", return_value=fake_idinfo):
            response = await client.post(
                "/api/v1/auth/login/KAKAO",
                json={
                    "id_token": "fake.kakao.id_token",
                    "nonce": "withdrawn-kakao-nonce",
                    "terms_agreed": True,
                    "privacy_agreed": True,
                },
            )

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_login_blocked_for_withdrawn_naver_user(client: AsyncClient) -> None:
    """
    탈퇴한 NAVER 계정으로 소셜 로그인 시도 시 400 Bad Request를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        _register_or_login_social_user에서 deleted_at IS NOT NULL 체크 후
        AlreadyWithdrawnException(400)이 발생해야 합니다.
        네이버 프로필 API 호출은 patch로 우회합니다.
    """
    withdrawn_user = _FakeUser(
        provider=ProviderEnum.NAVER,
        deleted_at=datetime.now(timezone.utc),
    )
    app.dependency_overrides[get_db] = _db_override_for_social_login(
        user=withdrawn_user
    )
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_cache_redis] = redis_override

    token_mock = MagicMock()
    token_mock.status_code = 200
    token_mock.json.return_value = {"access_token": "mocked-naver-access-token"}

    profile_mock = MagicMock()
    profile_mock.status_code = 200
    profile_mock.json.return_value = {
        "response": {
            "email": withdrawn_user.email,
            "id": withdrawn_user.social_id,
            "nickname": "탈퇴유저",
            "profile_image": None,
        }
    }

    mock_naver_client = AsyncMock()
    mock_naver_client.get = AsyncMock(side_effect=[token_mock, profile_mock])
    mock_naver_client.__aenter__ = AsyncMock(return_value=mock_naver_client)
    mock_naver_client.__aexit__ = AsyncMock(return_value=None)

    with patch(
        "app.domains.auth.service.httpx.AsyncClient", return_value=mock_naver_client
    ):
        response = await client.post(
            "/api/v1/auth/login/NAVER",
            json={
                "code": "mocked-code",
                "state": "mocked-state",
                "redirect_uri": "http://test/callback",
                "terms_agreed": True,
                "privacy_agreed": True,
            },
        )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
