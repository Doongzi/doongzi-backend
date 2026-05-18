import uuid
import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock, MagicMock, patch

from app.main import app
from app.db.session import get_db
from app.core.redis import get_cache_redis
from app.models.enums import ProviderEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


class _FakeGoogleUser:
    """구글 로그인 검증용 최소 유저 객체."""

    def __init__(self, provider: ProviderEnum = ProviderEnum.GOOGLE) -> None:
        self.id = uuid.uuid4()
        self.email = "google@example.com"
        self.password = None
        self.provider = provider
        self.social_id = "google-sub-12345"
        self.deleted_at = None


def _google_idinfo(
    email: str = "google@example.com",
    email_verified: bool = True,
    sub: str = "google-sub-12345",
    nonce: str = "google-nonce",
) -> dict:
    """
    Input:
        email (str): 구글 계정 이메일
        email_verified (bool): 이메일 인증 여부
        sub (str): 구글 고유 식별자

    Output:
        dict: id_token.verify_oauth2_token 반환값 모킹용 딕셔너리

    Exception: 없음

    Description:
        Google ID Token 검증 결과를 모킹하기 위한 딕셔너리를 반환합니다.
    """
    return {
        "email": email,
        "email_verified": email_verified,
        "sub": sub,
        "nonce": nonce,
    }


def _db_override_for_google_login(user=None, has_nest: bool = False):
    """
    Input:
        user: scalar_one_or_none 첫 번째 호출 결과 (유저 조회)
        has_nest (bool): Nest 존재 여부

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        process_google_login 서비스가 순서대로 수행하는 execute 호출을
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
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    async def _override():
        yield mock_db

    return _override


def _db_override_for_new_user(has_nest: bool = False, created_user=None):
    """
    Input:
        has_nest (bool): Nest 존재 여부
        created_user: refresh 후 반환될 유저 객체

    Output:
        async generator: 신규 유저 생성 플로우용 AsyncMock

    Exception: 없음

    Description:
        신규 유저 생성 시 닉네임 중복 검사, 유저 조회, Nest 조회 순서로 execute가 호출됩니다.
        - 첫 번째 execute: 닉네임 중복 검사 (scalar_one_or_none → None)
        - 두 번째 execute: User 조회 (scalar_one_or_none → None, 신규)
        - 세 번째 execute: Nest 조회 (scalar_one_or_none)
    """
    if created_user is None:
        created_user = _FakeGoogleUser()

    mock_db = AsyncMock()

    result_nickname = MagicMock()
    result_nickname.scalar_one_or_none.return_value = None  # 닉네임 중복 없음

    result_user = MagicMock()
    result_user.scalar_one_or_none.return_value = None  # 신규 유저

    result_nest = MagicMock()
    result_nest.scalar_one_or_none.return_value = uuid.uuid4() if has_nest else None

    mock_db.execute.side_effect = [result_nickname, result_user, result_nest]
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()

    async def _refresh(obj):
        obj.id = created_user.id

    mock_db.refresh = AsyncMock(side_effect=_refresh)

    async def _override():
        yield mock_db

    return _override, mock_db, created_user


def _redis_override():
    """
    Input: 없음

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        Redis 의존성을 AsyncMock으로 교체하는 팩토리입니다.
    """
    mock_redis = AsyncMock()
    mock_redis.set.return_value = True

    def _override():
        return mock_redis

    return _override, mock_redis


VALID_PAYLOAD = {
    "id_token": "valid-google-id-token",
    "nonce": "google-nonce",
    "terms_agreed": True,
    "privacy_agreed": True,
}
GOOGLE_LOGIN_URL = "/api/v1/auth/login/GOOGLE"


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_google_login_new_user_without_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        구글 신규 유저가 Nest 없이 로그인 시 200 OK와 redirect_url="/profile/nests/new"를 반환하는지 검증합니다.
    """
    db_override, _, created_user = _db_override_for_new_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    idinfo = _google_idinfo()
    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert not data["has_nest"]


@pytest.mark.asyncio
async def test_google_login_existing_user_with_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        기존 구글 유저(Nest 있음)로 로그인 시 200 OK와 redirect_url="/"을 반환하는지 검증합니다.
    """
    existing_user = _FakeGoogleUser()
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_google_login(
        user=existing_user, has_nest=True
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    idinfo = _google_idinfo()
    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    data = response.json()["data"]
    assert data["has_nest"]


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_google_login_local_account_conflict(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우

    Description:
        동일 이메일의 로컬 계정이 존재하는 경우 400 Bad Request를 반환하는지 확인합니다.
    """
    local_user = _FakeGoogleUser(provider=ProviderEnum.LOCAL)
    local_user.password = "hashed_password"

    app.dependency_overrides[get_db] = _db_override_for_google_login(user=local_user)

    idinfo = _google_idinfo()
    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_google_login_invalid_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우

    Description:
        유효하지 않은 ID Token으로 요청 시 401 Unauthorized를 반환하는지 확인합니다.
    """
    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token",
        side_effect=ValueError("Invalid token"),
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_google_login_nonce_missing(client: AsyncClient) -> None:
    """
    Description:
        Google ID Token은 유효하지만 요청 nonce가 없으면 401 Unauthorized를 반환합니다.
    """
    idinfo = _google_idinfo()
    payload = {key: value for key, value in VALID_PAYLOAD.items() if key != "nonce"}

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=payload)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_google_login_nonce_mismatch(client: AsyncClient) -> None:
    """
    Description:
        요청 nonce와 Google ID Token의 nonce가 다르면 401 Unauthorized를 반환합니다.
    """
    idinfo = _google_idinfo(nonce="google-token-nonce")
    payload = {**VALID_PAYLOAD, "nonce": "google-request-nonce"}

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=payload)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_google_login_email_not_provided(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우

    Description:
        이메일 정보 없이 로그인 시 400 Bad Request를 반환하는지 확인합니다.
        (Google 권한 미동의 시나리오)
    """
    idinfo = _google_idinfo(email="")
    idinfo["email"] = None  # 이메일 없음

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_google_login_email_not_verified(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우

    Description:
        email_verified=False인 구글 계정으로 로그인 시 400 Bad Request를 반환하는지 확인합니다.
        (Account Takeover 방어 검증)
    """
    idinfo = _google_idinfo(email_verified=False)

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_google_login_unsupported_provider(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422이 아닐 경우

    Description:
        지원하지 않는 provider("FACEBOOK") 요청 시 FastAPI가 422 Unprocessable Entity를
        자동 반환하는지 확인합니다. (ProviderEnum 타입 검증)
    """
    response = await client.post("/api/v1/auth/login/FACEBOOK", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# ---------------------------------------------------------------------------
# DB 검증 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_google_login_social_id_saved(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: social_id가 올바르게 저장되지 않은 경우

    Description:
        신규 구글 유저 가입 시 User 객체에 sub 클레임이 social_id로 저장되는지 검증합니다.
    """
    db_override, mock_db, _ = _db_override_for_new_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    expected_sub = "google-sub-unique-99999"
    idinfo = _google_idinfo(sub=expected_sub)

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    # db.add()에 전달된 User 객체에 social_id가 올바르게 설정되었는지 확인
    mock_db.add.assert_called_once()
    added_user = mock_db.add.call_args.args[0]
    assert added_user.social_id == expected_sub


@pytest.mark.asyncio
async def test_google_login_refresh_token_stored(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: Redis에 refresh token이 저장되지 않은 경우

    Description:
        구글 로그인 성공 시 리프레시 토큰이 Redis 화이트리스트에 저장되는지 검증합니다.
    """
    existing_user = _FakeGoogleUser()
    redis_override, mock_redis = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_google_login(
        user=existing_user, has_nest=False
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    idinfo = _google_idinfo()
    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    mock_redis.set.assert_called_once()
    call_args = mock_redis.set.call_args
    assert call_args.args[0] == f"auth:refresh_token:{existing_user.id}"
    assert call_args.args[1] == data["refresh_token"]
