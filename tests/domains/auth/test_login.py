import uuid
import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock, MagicMock, patch

from app.main import app
from app.db.session import get_db
from app.core.redis import get_cache_redis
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
        self.password = (
            get_password_hash("Password123!")
            if provider == ProviderEnum.LOCAL
            else None
        )
        self.provider = provider
        self.deleted_at = None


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


def _redis_override(stored_token: str | None = None, eval_result: int = 1):
    """
    Input:
        stored_token (str | None): redis.get 호출 시 반환할 저장된 토큰값
        eval_result (int): redis.eval 호출 시 반환할 Lua 스크립트 결과값 (1=성공, 0/-1=실패)

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        Redis 의존성을 AsyncMock으로 교체하는 팩토리입니다.
        - redis.get: stored_token 반환 (화이트리스트 조회 모킹)
        - redis.set: 성공 반환 (화이트리스트 저장 모킹)
        - redis.eval: eval_result 반환 (Lua 스크립트 원자적 rotation 모킹)
    """
    mock_redis = AsyncMock()
    mock_redis.get.return_value = stored_token
    mock_redis.set.return_value = True
    mock_redis.incr.return_value = 1
    mock_redis.expire.return_value = True
    mock_redis.delete.return_value = 1
    mock_redis.eval.return_value = eval_result

    def _override():
        return mock_redis

    return _override, mock_redis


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
        리프레시 토큰이 Redis에 저장(set) 호출되는지도 확인합니다.
    """
    user = _FakeUser()
    redis_override, mock_redis = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_login(user=user, has_nest=True)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "Bearer"
    assert data["has_nest"]

    # 리프레시 토큰이 Redis에 저장되었는지 검증
    mock_redis.set.assert_called_once()
    call_args = mock_redis.set.call_args
    assert call_args.args[0] == f"auth:refresh_token:{user.id}"
    assert call_args.args[1] == data["refresh_token"]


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
    redis_override, _ = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_login(user=user, has_nest=False)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert not data["has_nest"]


@pytest.mark.asyncio
async def test_login_success_clears_failure_counter(client: AsyncClient) -> None:
    """
    Description:
        로그인 성공 시 같은 IP+이메일 조합의 실패 카운터를 삭제합니다.
    """
    user = _FakeUser()
    redis_override, mock_redis = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_login(user=user)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK
    mock_redis.delete.assert_called_once()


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
async def test_login_email_not_found_runs_dummy_password_verify(
    client: AsyncClient,
) -> None:
    """
    Description:
        존재하지 않는 이메일도 dummy bcrypt 검증을 실행해 비밀번호 오답 경로와
        응답 시간 차이가 과도하게 벌어지지 않도록 합니다.
    """
    app.dependency_overrides[get_db] = _db_override_for_login(user=None)

    with patch(
        "app.domains.auth.service.verify_password", return_value=False
    ) as mock_verify:
        response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    mock_verify.assert_called_once()
    assert mock_verify.call_args.args[0] == VALID_PAYLOAD["password"]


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
async def test_login_wrong_password_records_failure(client: AsyncClient) -> None:
    """
    Description:
        비밀번호 오답 시 IP+이메일 조합의 실패 카운터를 증가시킵니다.
    """
    user = _FakeUser()
    redis_override, mock_redis = _redis_override()
    app.dependency_overrides[get_db] = _db_override_for_login(user=user)
    app.dependency_overrides[get_cache_redis] = redis_override

    payload = {**VALID_PAYLOAD, "password": "WrongPassword123!"}
    response = await client.post("/api/v1/auth/login", json=payload)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    mock_redis.incr.assert_called_once()
    mock_redis.expire.assert_called_once()


@pytest.mark.asyncio
async def test_login_rate_limit_blocks_when_failure_count_reached(
    client: AsyncClient,
) -> None:
    """
    Description:
        같은 IP+이메일 조합의 실패 횟수가 제한에 도달하면 429 Too Many Requests를 반환합니다.
    """
    redis_override, mock_redis = _redis_override(stored_token="5")
    app.dependency_overrides[get_db] = _db_override_for_login(user=_FakeUser())
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post("/api/v1/auth/login", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    mock_redis.incr.assert_not_called()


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
        AssertionError: 응답 코드가 200이 아니거나 토큰이 없을 경우 발생

    Description:
        Redis 화이트리스트에 등록된 유효한 리프레시 토큰으로 재발급 요청 시
        200 OK와 새로운 access_token, refresh_token(Rotation)을 반환하는지 검증합니다.
    """
    user_id = str(uuid.uuid4())
    refresh_token = create_refresh_token({"sub": user_id})

    # Redis 화이트리스트에 토큰이 저장되어 있는 상태 모킹
    redis_override, mock_redis = _redis_override(stored_token=refresh_token)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/token/refresh", json={"refresh_token": refresh_token}
    )

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "Bearer"
    assert "expires_in" in data

    # Rotation: Lua 스크립트로 Redis 원자적 교체가 호출되었는지 검증
    mock_redis.eval.assert_called_once()
    call_args = mock_redis.eval.call_args
    assert call_args.args[2] == f"auth:refresh_token:{user_id}"  # key
    assert call_args.args[4] == data["refresh_token"]  # new_refresh_token


@pytest.mark.asyncio
async def test_token_refresh_not_in_whitelist(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        서명은 유효하지만 Redis 화이트리스트에 없는 리프레시 토큰으로
        재발급 요청 시 401 Unauthorized를 반환하는지 확인합니다.
    """
    user_id = str(uuid.uuid4())
    refresh_token = create_refresh_token({"sub": user_id})

    # Redis에 저장된 토큰 없음 (로그아웃 또는 만료 상태) → Lua 스크립트가 0 반환
    redis_override, _ = _redis_override(eval_result=0)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/token/refresh", json={"refresh_token": refresh_token}
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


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
