import uuid
import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock, MagicMock

from app.main import app
from app.db.session import get_db
from app.core.redis import get_cache_redis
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


def _redis_override(eval_result: int = 1):
    """
    Input:
        eval_result (int): redis.eval 호출 시 반환할 Lua 스크립트 결과값
                           (1=성공, 0=토큰 없음, -1=토큰 불일치)

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        Redis 의존성을 AsyncMock으로 교체하는 팩토리입니다.
        - redis.eval: Lua 스크립트 원자적 토큰 검증·삭제 모킹
        - redis.delete: refresh token 세션 무효화 모킹
    """
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None
    mock_redis.eval.return_value = eval_result
    mock_redis.delete.return_value = 1
    mock_redis.incr.return_value = 1
    mock_redis.expire.return_value = True

    def _override():
        return mock_redis

    return _override, mock_redis


def _redis_verify_override(saved_token: str | None = None):
    """
    Input:
        saved_token (str | None): redis.get 호출 시 반환할 값 (None이면 키 없음)

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음

    Description:
        /password/token/verify 엔드포인트용 Redis 의존성 오버라이드 팩토리입니다.
        - redis.get: 저장된 토큰 조회 모킹
        - redis.delete: 호출 여부 검증용 (삭제하지 않아야 함)
    """
    mock_redis = AsyncMock()
    mock_redis.get.side_effect = [None, saved_token]
    mock_redis.delete.return_value = 1
    mock_redis.incr.return_value = 1
    mock_redis.expire.return_value = True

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
        유효한 토큰과 새 비밀번호로 재설정 요청 시 200 OK를 반환하는지 검증합니다.
        Lua 스크립트로 토큰 검증·삭제가 원자적으로 호출되는지,
        기존 refresh token 세션 무효화를 위해 delete가 호출되는지도 확인합니다.
    """
    user = _FakeUser()
    redis_override, mock_redis = _redis_override(eval_result=1)
    app.dependency_overrides[get_db] = _db_override(user=user)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post("/api/v1/auth/password/reset", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_200_OK

    # Lua 스크립트(토큰 검증 + 삭제)가 호출되었는지 검증
    mock_redis.eval.assert_called_once()
    eval_args = mock_redis.eval.call_args
    assert eval_args.args[2] == f"auth:password_reset:{VALID_PAYLOAD['email']}"  # key
    assert eval_args.args[3] == VALID_TOKEN  # token

    # 기존 세션 무효화를 위해 refresh token이 삭제되었는지 검증
    mock_redis.delete.assert_any_call(f"auth:refresh_token:{user.id}")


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
    redis_override, _ = _redis_override(eval_result=0)  # 키 없음 → 404
    app.dependency_overrides[get_cache_redis] = redis_override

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
    redis_override, _ = _redis_override(eval_result=-1)  # 토큰 불일치 → 401
    app.dependency_overrides[get_cache_redis] = redis_override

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

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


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

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# ---------------------------------------------------------------------------
# /password/token/verify 테스트
# ---------------------------------------------------------------------------

VERIFY_PAYLOAD = {
    "email": "reset@example.com",
    "token": VALID_TOKEN,
}


@pytest.mark.asyncio
async def test_verify_password_token_success(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        Redis에 일치하는 토큰이 존재할 때 200 OK를 반환하는지 확인합니다.
    """
    redis_override, _ = _redis_verify_override(saved_token=VALID_TOKEN)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/password/token/verify", json=VERIFY_PAYLOAD
    )

    assert response.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_verify_password_token_not_found(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생

    Description:
        Redis에 토큰이 존재하지 않거나 만료된 경우 404 Not Found를 반환하는지 확인합니다.
    """
    redis_override, _ = _redis_verify_override(saved_token=None)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/password/token/verify", json=VERIFY_PAYLOAD
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_verify_password_token_mismatch(client: AsyncClient) -> None:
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
    redis_override, _ = _redis_verify_override(saved_token=str(uuid.uuid4()))
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/password/token/verify", json=VERIFY_PAYLOAD
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_verify_password_token_does_not_delete_token(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: redis.delete가 호출되거나 응답 코드가 200이 아닐 경우 발생

    Description:
        토큰 검증 성공 후 Redis의 auth:password_reset:{email} 키가 삭제되지 않음을 확인합니다.
        이 계약이 깨지면 이후 /password/reset 요청이 404를 반환하게 됩니다.
    """
    redis_override, mock_redis = _redis_verify_override(saved_token=VALID_TOKEN)
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/password/token/verify", json=VERIFY_PAYLOAD
    )

    assert response.status_code == status.HTTP_200_OK
    reset_key = f"auth:password_reset:{VERIFY_PAYLOAD['email']}"
    assert all(call.args[0] != reset_key for call in mock_redis.delete.call_args_list)


@pytest.mark.asyncio
async def test_verify_password_token_mismatch_records_failure(
    client: AsyncClient,
) -> None:
    """
    Description:
        비밀번호 재설정 토큰 검증 실패 시 같은 IP+이메일 조합의 실패 카운터를 증가시킵니다.
    """
    redis_override, mock_redis = _redis_verify_override(saved_token=str(uuid.uuid4()))
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/password/token/verify", json=VERIFY_PAYLOAD
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    mock_redis.incr.assert_called_once()
    mock_redis.expire.assert_called_once()


@pytest.mark.asyncio
async def test_verify_password_token_rate_limit_blocks_when_failure_count_reached(
    client: AsyncClient,
) -> None:
    """
    Description:
        같은 IP+이메일 조합의 토큰 검증 실패 횟수가 제한에 도달하면 429를 반환합니다.
    """
    redis_override, mock_redis = _redis_verify_override(saved_token=VALID_TOKEN)
    mock_redis.get.side_effect = ["5"]
    app.dependency_overrides[get_cache_redis] = redis_override

    response = await client.post(
        "/api/v1/auth/password/token/verify", json=VERIFY_PAYLOAD
    )

    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    reset_key = f"auth:password_reset:{VERIFY_PAYLOAD['email']}"
    assert all(call.args[0] != reset_key for call in mock_redis.get.call_args_list)
