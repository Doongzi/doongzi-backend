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


class _FakeNaverUser:
    """네이버 로그인 검증용 최소 유저 객체."""

    def __init__(self, provider: ProviderEnum = ProviderEnum.NAVER) -> None:
        self.id = uuid.uuid4()
        self.email = "naver@example.com"
        self.password = None
        self.provider = provider
        self.social_id = "naver-id-12345"
        self.profile_url = None
        self.deleted_at = None


def _naver_user_info(
    email: str = "naver@example.com",
    id: str = "naver-id-12345",
    nickname: str = "네이버유저",
    profile_image: str = "https://example.com/profile.jpg",
) -> dict:
    """
    Input:
        email (str): 네이버 계정 이메일
        id (str): 네이버 고유 식별자
        nickname (str): 네이버 닉네임
        profile_image (str): 네이버 프로필 이미지 URL

    Output:
        dict: 네이버 프로필 API 응답 response 필드 모킹용 딕셔너리

    Exception: 없음

    Description:
        네이버 프로필 API(https://openapi.naver.com/v1/nid/me) 응답의
        response 필드를 모킹하기 위한 딕셔너리를 반환합니다.
    """
    return {
        "email": email,
        "id": id,
        "nickname": nickname,
        "profile_image": profile_image,
    }


def _patch_naver_api(user_info: dict, status_code: int = 200):
    """
    Input:
        user_info (dict): 네이버 프로필 API 응답의 response 필드
        status_code (int): HTTP 응답 상태 코드 (기본값 200)

    Output:
        patch: httpx.AsyncClient를 모킹하는 컨텍스트 매니저

    Exception: 없음

    Description:
        process_naver_login 내부의 httpx.AsyncClient.get 호출을 모킹합니다.
        status_code가 200이면 user_info를 포함한 정상 응답을 반환하고,
        그 외의 경우 빈 response를 포함한 에러 응답을 반환합니다.
    """
    mock_response = MagicMock()
    mock_response.status_code = status_code
    mock_response.json.return_value = (
        {"response": user_info} if status_code == 200 else {}
    )

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_response)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    return patch("app.domains.auth.service.httpx.AsyncClient", return_value=mock_client)


def _db_override_for_naver_login(user=None, has_nest: bool = False):
    """
    Input:
        user: scalar_one_or_none 첫 번째 호출 결과 (유저 조회)
        has_nest (bool): Nest 존재 여부

    Output:
        async generator: AsyncSession 역할의 AsyncMock

    Exception: 없음

    Description:
        process_naver_login 서비스가 순서대로 수행하는 execute 호출을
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


def _db_override_for_new_naver_user(has_nest: bool = False, created_user=None):
    """
    Input:
        has_nest (bool): Nest 존재 여부
        created_user: refresh 후 반환될 유저 객체

    Output:
        tuple[callable, AsyncMock, _FakeNaverUser]: (의존성 오버라이드 함수, mock DB, 생성 유저)

    Exception: 없음

    Description:
        신규 네이버 유저 생성 시 execute 호출 순서:
        - 첫 번째 execute: User 조회 (scalar_one_or_none → None, 신규)
        - 두 번째 execute: Nest 조회 (scalar_one_or_none)
        닉네임이 항상 제공되므로 generate_random_nickname 호출 없음.
    """
    if created_user is None:
        created_user = _FakeNaverUser()

    mock_db = AsyncMock()

    result_user = MagicMock()
    result_user.scalar_one_or_none.return_value = None  # 신규 유저

    result_nest = MagicMock()
    result_nest.scalar_one_or_none.return_value = uuid.uuid4() if has_nest else None

    mock_db.execute.side_effect = [result_user, result_nest]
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
    "access_token": "valid-naver-access-token",
    "terms_agreed": True,
    "privacy_agreed": True,
}
NAVER_LOGIN_URL = "/api/v1/auth/login/NAVER"


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_naver_login_new_user_without_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        네이버 신규 유저가 Nest 없이 로그인 시 200 OK와 redirect_url="/profile/nests/new"를 반환하는지 검증합니다.
    """
    db_override, _, _ = _db_override_for_new_naver_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    with _patch_naver_api(_naver_user_info()):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert not data["has_nest"]


@pytest.mark.asyncio
async def test_naver_login_existing_user_with_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        기존 네이버 유저(Nest 있음)로 로그인 시 200 OK와 redirect_url="/"을 반환하는지 검증합니다.
    """
    existing_user = _FakeNaverUser()
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_naver_login(
        user=existing_user, has_nest=True
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    with _patch_naver_api(_naver_user_info()):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["data"]["has_nest"]


@pytest.mark.asyncio
async def test_naver_login_existing_user_without_nest(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우

    Description:
        기존 네이버 유저(Nest 없음)로 로그인 시 200 OK와 redirect_url="/profile/nests/new"를 반환하는지 검증합니다.
    """
    existing_user = _FakeNaverUser()
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_naver_login(
        user=existing_user, has_nest=False
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    with _patch_naver_api(_naver_user_info()):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    assert not response.json()["data"]["has_nest"]


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_naver_login_invalid_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우

    Description:
        유효하지 않은 access_token으로 요청 시 네이버 프로필 API가 비-200을 반환하고
        401 Unauthorized가 반환되는지 검증합니다.
    """
    with _patch_naver_api({}, status_code=401):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_naver_login_email_not_provided(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우

    Description:
        네이버 프로필 API 응답에 이메일이 없을 때 400 Bad Request를 반환하는지 검증합니다.
        (이메일 제공 동의 미선택 시나리오)
    """
    db_override, _, _ = _db_override_for_new_naver_user(has_nest=False)
    app.dependency_overrides[get_db] = db_override

    user_info = _naver_user_info()
    user_info["email"] = None

    with _patch_naver_api(user_info):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_naver_login_local_account_conflict(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우

    Description:
        동일 이메일의 로컬 계정이 존재하는 경우 400 Bad Request를 반환하는지 검증합니다.
    """
    local_user = _FakeNaverUser(provider=ProviderEnum.LOCAL)
    local_user.password = "hashed_password"

    app.dependency_overrides[get_db] = _db_override_for_naver_login(user=local_user)

    with _patch_naver_api(_naver_user_info()):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# DB 검증 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_naver_login_social_id_saved(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: social_id가 올바르게 저장되지 않은 경우

    Description:
        신규 네이버 유저 가입 시 User 객체에 네이버 id가 social_id로 저장되는지 검증합니다.
    """
    db_override, mock_db, _ = _db_override_for_new_naver_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    expected_id = "naver-id-unique-99999"
    user_info = _naver_user_info(id=expected_id)

    with _patch_naver_api(user_info):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    mock_db.add.assert_called_once()
    added_user = mock_db.add.call_args.args[0]
    assert added_user.social_id == expected_id


@pytest.mark.asyncio
async def test_naver_login_nickname_saved(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: nickname이 올바르게 저장되지 않은 경우

    Description:
        신규 네이버 유저 가입 시 User 객체에 네이버 nickname이 저장되는지 검증합니다.
    """
    db_override, mock_db, _ = _db_override_for_new_naver_user(has_nest=False)
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[get_cache_redis] = redis_override

    expected_nickname = "테스트네이버유저"
    user_info = _naver_user_info(nickname=expected_nickname)

    with _patch_naver_api(user_info):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    mock_db.add.assert_called_once()
    added_user = mock_db.add.call_args.args[0]
    assert added_user.nickname == expected_nickname


@pytest.mark.asyncio
async def test_naver_login_profile_url_updated(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: profile_url이 갱신되지 않은 경우

    Description:
        기존 네이버 유저의 프로필 이미지가 변경된 경우 DB에 반영되는지 검증합니다.
        네이버 프로필 API의 profile_image 필드가 User.profile_url에 저장됩니다.
    """
    existing_user = _FakeNaverUser()
    existing_user.profile_url = "https://old-profile.com/old.jpg"

    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_naver_login(
        user=existing_user, has_nest=False
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    new_profile_image = "https://new-profile.com/new.jpg"
    user_info = _naver_user_info(profile_image=new_profile_image)

    with _patch_naver_api(user_info):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    assert existing_user.profile_url == new_profile_image


@pytest.mark.asyncio
async def test_naver_login_refresh_token_stored(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: Redis에 refresh token이 저장되지 않은 경우

    Description:
        네이버 로그인 성공 시 리프레시 토큰이 Redis 화이트리스트에 저장되는지 검증합니다.
    """
    existing_user = _FakeNaverUser()
    redis_override, mock_redis = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_naver_login(
        user=existing_user, has_nest=False
    )
    app.dependency_overrides[get_cache_redis] = redis_override

    with _patch_naver_api(_naver_user_info()):
        response = await client.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    mock_redis.set.assert_called_once()
    call_args = mock_redis.set.call_args
    assert call_args.args[0] == f"auth:refresh_token:{existing_user.id}"
    assert call_args.args[1] == data["refresh_token"]
