import uuid
import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock, MagicMock, patch

import jwt

from app.main import app
from app.db.session import get_db
from app.core.redis import get_cache_redis
from app.models.enums import ProviderEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


class _FakeKakaoUser:
    """카카오 로그인 검증용 최소 유저 객체."""

    def __init__(self, provider: ProviderEnum = ProviderEnum.KAKAO) -> None:
        self.id = uuid.uuid4()
        self.email = "kakao@example.com"
        self.password = None
        self.provider = provider
        self.social_id = "kakao-sub-12345"
        self.profile_url = None
        self.deleted_at = None


def _kakao_idinfo(
    email: str = "kakao@example.com",
    sub: str = "kakao-sub-12345",
    nickname: str = "카카오유저",
    picture: str = "https://example.com/profile.jpg",
    nonce: str = "mocked-kakao-nonce",
) -> dict:
    """
    Input:
        email (str): 카카오 계정 이메일
        sub (str): 카카오 고유 식별자
        nickname (str): 카카오 닉네임
        picture (str): 카카오 프로필 이미지 URL

    Output:
        dict: jwt.decode 반환값 모킹용 딕셔너리

    Exception: 없음

    Description:
        카카오 ID Token 검증 결과를 모킹하기 위한 딕셔너리를 반환합니다.
    """
    return {
        "email": email,
        "sub": sub,
        "nickname": nickname,
        "picture": picture,
        "nonce": nonce,
    }


def _db_override_for_kakao_login(user=None, has_nest: bool = False):
    """
    Input:
        user: scalar_one_or_none 첫 번째 호출 결과 (유저 조회)
        has_nest (bool): Nest 존재 여부

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        process_kakao_login 서비스가 순서대로 수행하는 execute 호출을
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


def _db_override_for_new_kakao_user(has_nest: bool = False, created_user=None):
    """
    Input:
        has_nest (bool): Nest 존재 여부
        created_user: refresh 후 반환될 유저 객체

    Output:
        tuple[callable, AsyncMock, _FakeKakaoUser]: (의존성 오버라이드 함수, mock DB, 생성 유저)

    Exception: 없음

    Description:
        신규 카카오 유저 생성 시 execute 호출 순서:
        - 첫 번째 execute: 닉네임 중복 검사 (scalar_one_or_none → None)
        - 두 번째 execute: User 조회 (scalar_one_or_none → None, 신규)
        - 세 번째 execute: Nest 조회 (scalar_one_or_none)
    """
    if created_user is None:
        created_user = _FakeKakaoUser()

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


def _patch_kakao_jwt(idinfo: dict):
    """
    Input:
        idinfo (dict): jwt.decode 반환값으로 사용할 딕셔너리

    Output:
        tuple[patch, patch]: (PyJWKClient 패치, jwt.decode 패치) 컨텍스트 매니저 튜플

    Exception: 없음

    Description:
        process_kakao_login 내부의 PyJWKClient JWKS 조회와 jwt.decode 를 모킹합니다.
        - KAKAO_CLIENT_ID는 실제 Settings(`.env.local`)에 있으므로 별도 패치 불필요
        - signing_key.key는 MagicMock으로 대체됩니다
    """
    mock_signing_key = MagicMock()
    mock_signing_key.key = MagicMock()

    mock_jwks_client = MagicMock()
    mock_jwks_client.get_signing_key_from_jwt.return_value = mock_signing_key

    jwks_patch = patch(
        "app.domains.auth.service.PyJWKClient",
        return_value=mock_jwks_client,
    )
    decode_patch = patch(
        "app.domains.auth.service.jwt.decode",
        return_value=idinfo,
    )
    return jwks_patch, decode_patch


def _patch_kakao_token_api(
    id_token: str | None = "exchanged-kakao-id-token", status_code: int = 200
):
    token_mock = MagicMock()
    token_mock.status_code = status_code
    token_mock.json.return_value = {"id_token": id_token} if id_token else {}

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=token_mock)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    return (
        patch("app.domains.auth.service.httpx.AsyncClient", return_value=mock_client),
        mock_client,
    )


VALID_PAYLOAD = {
    "id_token": "valid-kakao-id-token",
    "nonce": "mocked-kakao-nonce",
    "terms_agreed": True,
    "privacy_agreed": True,
}
VALID_CODE_PAYLOAD = {
    "code": "mocked-kakao-auth-code",
    "nonce": "mocked-kakao-nonce",
    "redirect_uri": "http://localhost:3000/oauth/kakao/callback",
    "terms_agreed": True,
    "privacy_agreed": True,
}
KAKAO_LOGIN_URL = "/api/v1/auth/login/KAKAO"


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_kakao_login_new_user_without_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        카카오 신규 유저가 Nest 없이 로그인 시 200 OK와 redirect_url="/profile/nests/new"를 반환하는지 검증합니다.
    """
    db_override, _, _ = _db_override_for_new_kakao_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert not data["has_nest"]


@pytest.mark.asyncio
async def test_kakao_login_existing_user_with_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        기존 카카오 유저(Nest 있음)로 로그인 시 200 OK와 redirect_url="/"을 반환하는지 검증합니다.
    """
    existing_user = _FakeKakaoUser()
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_kakao_login(
        user=existing_user, has_nest=True
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    data = response.json()["data"]
    assert data["has_nest"]


@pytest.mark.asyncio
async def test_kakao_login_existing_user_without_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        기존 카카오 유저(Nest 없음)로 로그인 시 200 OK와 redirect_url="/profile/nests/new"를 반환하는지 검증합니다.
    """
    existing_user = _FakeKakaoUser()
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_kakao_login(
        user=existing_user, has_nest=False
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    data = response.json()["data"]
    assert not data["has_nest"]


@pytest.mark.asyncio
async def test_kakao_code_login_exchanges_id_token(client: AsyncClient) -> None:
    """
    Description:
        카카오 인가 코드 요청은 서버에서 ID 토큰으로 교환한 뒤 기존 JWT 검증 흐름으로 로그인합니다.
    """
    existing_user = _FakeKakaoUser()
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_kakao_login(
        user=existing_user, has_nest=False
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    exchanged_id_token = "exchanged-kakao-id-token"
    token_patch, mock_client = _patch_kakao_token_api(exchanged_id_token)
    jwks_patch, decode_patch = _patch_kakao_jwt(_kakao_idinfo())

    with token_patch, jwks_patch, decode_patch as mock_decode:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_CODE_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    mock_client.post.assert_called_once()
    token_call = mock_client.post.call_args
    assert token_call.args[0] == "https://kauth.kakao.com/oauth/token"
    assert token_call.kwargs["data"]["code"] == VALID_CODE_PAYLOAD["code"]
    assert (
        token_call.kwargs["data"]["redirect_uri"] == VALID_CODE_PAYLOAD["redirect_uri"]
    )
    assert mock_decode.call_args.args[0] == exchanged_id_token


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_kakao_login_invalid_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우

    Description:
        유효하지 않은 카카오 ID Token으로 요청 시 401 Unauthorized를 반환하는지 확인합니다.
        (서명 검증 실패 / 토큰 만료 시나리오)
    """
    mock_signing_key = MagicMock()
    mock_jwks_client = MagicMock()
    mock_jwks_client.get_signing_key_from_jwt.return_value = mock_signing_key

    with patch("app.domains.auth.service.PyJWKClient", return_value=mock_jwks_client):
        with patch(
            "app.domains.auth.service.jwt.decode",
            side_effect=jwt.PyJWTError("Invalid token"),
        ):
            response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_kakao_login_missing_nonce(client: AsyncClient) -> None:
    """
    Description:
        카카오 로그인 요청에 nonce가 없으면 401 Unauthorized를 반환합니다.
    """
    payload = {**VALID_PAYLOAD}
    payload.pop("nonce")

    jwks_patch, decode_patch = _patch_kakao_jwt(_kakao_idinfo())
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=payload)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_kakao_login_nonce_mismatch(client: AsyncClient) -> None:
    """
    Description:
        요청 nonce와 카카오 ID 토큰 nonce가 다르면 401 Unauthorized를 반환합니다.
    """
    payload = {**VALID_PAYLOAD, "nonce": "request-nonce"}

    jwks_patch, decode_patch = _patch_kakao_jwt(_kakao_idinfo(nonce="token-nonce"))
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=payload)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_kakao_code_login_token_exchange_failed(client: AsyncClient) -> None:
    """
    Description:
        카카오 인가 코드 토큰 교환이 실패하면 401 Unauthorized를 반환합니다.
    """
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_kakao_login(user=None)
    app.dependency_overrides[get_cache_redis] = redis_override

    token_patch, _ = _patch_kakao_token_api(id_token=None, status_code=401)
    with token_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_CODE_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_kakao_login_email_not_provided(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우

    Description:
        이메일 정보 없이 로그인 시 400 Bad Request를 반환하는지 확인합니다.
        (카카오 이메일 제공 동의 미선택 시나리오)
    """
    idinfo = _kakao_idinfo()
    idinfo["email"] = None  # 이메일 없음

    db_override, _, _ = _db_override_for_new_kakao_user(has_nest=False)
    app.dependency_overrides[get_db] = db_override

    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_kakao_login_local_account_conflict(client: AsyncClient) -> None:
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
    local_user = _FakeKakaoUser(provider=ProviderEnum.LOCAL)
    local_user.password = "hashed_password"

    app.dependency_overrides[get_db] = _db_override_for_kakao_login(user=local_user)

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# DB 검증 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_kakao_login_social_id_saved(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: social_id가 올바르게 저장되지 않은 경우

    Description:
        신규 카카오 유저 가입 시 User 객체에 sub 클레임이 social_id로 저장되는지 검증합니다.
    """
    db_override, mock_db, _ = _db_override_for_new_kakao_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    expected_sub = "kakao-sub-unique-99999"
    idinfo = _kakao_idinfo(sub=expected_sub)

    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    mock_db.add.assert_called_once()
    added_user = mock_db.add.call_args.args[0]
    assert added_user.social_id == expected_sub


@pytest.mark.asyncio
async def test_kakao_login_nickname_saved(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: nickname이 올바르게 저장되지 않은 경우

    Description:
        신규 카카오 유저 가입 시 User 객체에 카카오 nickname이 올바르게 저장되는지 검증합니다.
    """
    db_override, mock_db, _ = _db_override_for_new_kakao_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    expected_nickname = "테스트닉네임"
    idinfo = _kakao_idinfo(nickname=expected_nickname)

    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    mock_db.add.assert_called_once()
    added_user = mock_db.add.call_args.args[0]
    assert added_user.nickname == expected_nickname


@pytest.mark.asyncio
async def test_kakao_login_refresh_token_stored(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: Redis에 refresh token이 저장되지 않은 경우

    Description:
        카카오 로그인 성공 시 리프레시 토큰이 Redis 화이트리스트에 저장되는지 검증합니다.
    """
    existing_user = _FakeKakaoUser()
    redis_override, mock_redis = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_kakao_login(
        user=existing_user, has_nest=False
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt(idinfo)
    with jwks_patch, decode_patch:
        response = await client.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    mock_redis.set.assert_called_once()
    call_args = mock_redis.set.call_args
    assert call_args.args[0] == f"auth:refresh_token:{existing_user.id}"
    assert call_args.args[1] == data["refresh_token"]
