import re
import pytest
from datetime import date
from httpx import AsyncClient
from fastapi import status
from unittest.mock import AsyncMock, MagicMock
from redis.asyncio import Redis

from app.main import app
from app.db.session import get_db


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


def _adult_birth() -> str:
    """만 20세 생년월일을 YYYY-MM-DD 문자열로 반환합니다."""
    today = date.today()
    return date(today.year - 20, today.month, today.day).isoformat()


def _minor_birth() -> str:
    """만 13세(14세 미만) 생년월일을 YYYY-MM-DD 문자열로 반환합니다."""
    today = date.today()
    return date(today.year - 13, today.month, today.day).isoformat()


class _FakeUser:
    """DB 중복 검증용 최소 유저 객체."""

    def __init__(self, email: str, nickname: str) -> None:
        self.email = email
        self.nickname = nickname


def _db_override(existing_users: list | None = None):
    """
    DB 세션 의존성을 대체하는 async 제너레이터 팩토리.

    Input:
        existing_users (list | None): execute 쿼리 결과로 반환할 유저 목록

    Output:
        async generator: AsyncSession 역할의 AsyncMock을 yield

    Exception: 없음

    Description:
        - app.dependency_overrides[get_db]에 주입하여 실제 DB 없이 쿼리 결과를 제어합니다.
    """
    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = existing_users or []
    mock_db.execute.return_value = mock_result

    async def _override():
        yield mock_db

    return _override


VALID_PAYLOAD = {
    "email": "signup@example.com",
    "password": "password123!",
    "nickname": "테스트유저",
    "birth": _adult_birth(),
    "terms_agreed": True,
    "privacy_agreed": True,
}


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_signup_success(client: AsyncClient, redis: Redis) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처

    Output:
        None

    Exception:
        AssertionError: 응답 코드, 응답 데이터 또는 Redis 상태가 예상과 다를 경우 발생

    Description:
        Redis에 이메일 인증 완료 키를 사전 적재하고 유효한 데이터로 회원가입 요청 시
        201 Created와 리다이렉트 URL을 반환하고, 인증 완료 키가 파기되는지 통합 검증합니다.
    """
    email = VALID_PAYLOAD["email"]
    verified_key = f"auth:email_verified:{email}"

    # 이메일 인증 완료 키 사전 적재
    await redis.set(verified_key, "1", ex=1800)

    # DB 중복 없음으로 모킹
    app.dependency_overrides[get_db] = _db_override(existing_users=[])

    response = await client.post("/api/v1/auth/signup", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_201_CREATED

    # 토큰 발급 확인
    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "Bearer"
    assert data["has_nest"] is False

    # 가입 성공 후 인증 완료 키 파기 확인
    remaining = await redis.get(verified_key)
    assert remaining is None


# ---------------------------------------------------------------------------
# 나이 검증
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_signup_under_age(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        만 14세 미만(만 13세) 생년월일로 회원가입 요청 시
        400 Bad Request를 반환하는지 확인합니다.
    """
    payload = {**VALID_PAYLOAD, "birth": _minor_birth()}
    response = await client.post("/api/v1/auth/signup", json=payload)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# 이메일 인증 검증
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_signup_email_not_verified(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        Redis에 이메일 인증 완료 키가 없는 상태에서 회원가입 요청 시
        401 Unauthorized를 반환하는지 확인합니다.
    """
    # Redis에 인증 완료 키를 적재하지 않은 채 요청
    response = await client.post("/api/v1/auth/signup", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# 중복 검증
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_signup_duplicate_email(client: AsyncClient, redis: Redis) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        동일한 이메일이 이미 DB에 존재하는 상황을 모킹한 뒤 회원가입 요청 시
        400 Bad Request를 반환하는지 확인합니다.
    """
    email = VALID_PAYLOAD["email"]
    await redis.set(f"auth:email_verified:{email}", "1", ex=1800)

    # 동일 이메일을 가진 유저가 이미 존재
    app.dependency_overrides[get_db] = _db_override(
        existing_users=[_FakeUser(email=email, nickname="다른닉네임")]
    )

    response = await client.post("/api/v1/auth/signup", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_signup_duplicate_nickname(client: AsyncClient, redis: Redis) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        동일한 닉네임이 이미 DB에 존재하는 상황을 모킹한 뒤 회원가입 요청 시
        400 Bad Request를 반환하는지 확인합니다.
    """
    email = VALID_PAYLOAD["email"]
    nickname = VALID_PAYLOAD["nickname"]
    await redis.set(f"auth:email_verified:{email}", "1", ex=1800)

    # 다른 이메일이지만 동일 닉네임을 가진 유저가 이미 존재
    app.dependency_overrides[get_db] = _db_override(
        existing_users=[_FakeUser(email="other@example.com", nickname=nickname)]
    )

    response = await client.post("/api/v1/auth/signup", json=VALID_PAYLOAD)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# 입력값 형식 검증 (Pydantic, 422)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_signup_invalid_password(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422가 아니거나 에러 필드가 password가 아닐 경우 발생

    Description:
        비밀번호 정책(영문(ASCII)/숫자/특수문자 혼합 10자 이상, 공백 불가)을 위반하는 값으로
        회원가입 요청 시 422 Unprocessable Content와 함께 password 필드 에러가 반환되는지 검증합니다.
    """
    invalid_passwords = [
        "onlyletters!",  # 숫자 없음
        "1234567890!",  # 영문 없음
        "password123",  # 특수문자 없음
        "short1!",  # 10자 미만
        "비밀번호123!",  # 한글은 영문으로 불인정
        "pass word123!",  # 공백 포함
    ]

    for pw in invalid_passwords:
        payload = {**VALID_PAYLOAD, "password": pw}
        response = await client.post("/api/v1/auth/signup", json=payload)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, (
            f"비밀번호 '{pw}'가 422를 반환해야 합니다."
        )

        response_data = response.json()
        assert response_data["status"] == 422
        assert response_data["data"][0]["field"] == "password"


@pytest.mark.asyncio
async def test_signup_invalid_email(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422가 아니거나 에러 필드가 email이 아닐 경우 발생

    Description:
        이메일 형식에 맞지 않는 값으로 회원가입 요청 시
        422 Unprocessable Content와 함께 email 필드 에러가 반환되는지 검증합니다.
    """
    invalid_emails = ["notanemail", "missing@", "@nodomain.com", "no-at-sign"]

    for email in invalid_emails:
        payload = {**VALID_PAYLOAD, "email": email}
        response = await client.post("/api/v1/auth/signup", json=payload)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, (
            f"이메일 '{email}'이 422를 반환해야 합니다."
        )

        response_data = response.json()
        assert response_data["status"] == 422
        assert response_data["data"][0]["field"] == "email"


# ---------------------------------------------------------------------------
# 랜덤 닉네임 생성
# ---------------------------------------------------------------------------


def _db_override_for_nickname(duplicate: bool = False):
    """
    Input:
        duplicate (bool): True이면 모든 닉네임 조회에 중복 결과를 반환

    Output:
        async generator: scalar_one_or_none를 제어하는 AsyncMock DB 세션

    Exception: 없음

    Description:
        generate_random_nickname 서비스가 사용하는 scalar_one_or_none 호출을
        제어하기 위한 DB 의존성 오버라이드 팩토리입니다.
    """
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = "existing-id" if duplicate else None
    mock_db.execute.return_value = mock_result

    async def _override():
        yield mock_db

    return _override


@pytest.mark.asyncio
async def test_get_random_nickname_success(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 닉네임 형식이 올바르지 않을 경우 발생

    Description:
        DB에 중복 닉네임이 없는 상황에서 랜덤 닉네임 생성 요청 시
        200 OK와 함께 "형용사 새이름 4자리숫자" 형식의 닉네임을 반환하는지 검증합니다.
    """
    app.dependency_overrides[get_db] = _db_override_for_nickname(duplicate=False)

    response = await client.get("/api/v1/auth/nickname/random")

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert "nickname" in data

    nickname = data["nickname"]
    assert isinstance(nickname, str)
    # "형용사 새이름 4자리숫자" 형식 검증 (예: "포근한 오목눈이 1234")
    assert re.match(r"^.+ .+ \d{4}$", nickname), (
        f"닉네임 '{nickname}'이 올바른 형식(형용사 새이름 숫자)이 아닙니다."
    )


@pytest.mark.asyncio
async def test_get_random_nickname_fallback_on_all_duplicates(
    client: AsyncClient,
) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 fallback 닉네임 형식이 올바르지 않을 경우 발생

    Description:
        DB 조회 시 5회 모두 중복으로 반환되는 상황에서 랜덤 닉네임 생성 요청 시
        200 OK와 함께 "아기새{6자리 hex}" 형식의 fallback 닉네임을 반환하는지 검증합니다.
    """
    app.dependency_overrides[get_db] = _db_override_for_nickname(duplicate=True)

    response = await client.get("/api/v1/auth/nickname/random")

    assert response.status_code == status.HTTP_200_OK

    data = response.json()["data"]
    assert "nickname" in data

    nickname = data["nickname"]
    assert isinstance(nickname, str)
    # "아기새{6자리 hex}" 형식 검증 (예: "아기새1a2b3c")
    assert re.match(r"^아기새[0-9a-f]{6}$", nickname), (
        f"닉네임 '{nickname}'이 fallback 형식(아기새+6자리hex)이 아닙니다."
    )


@pytest.mark.asyncio
async def test_signup_invalid_nickname_length(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422가 아니거나 에러 필드가 nickname이 아닐 경우 발생

    Description:
        닉네임 길이 제한(2자 이상 20자 이하)을 벗어난 값으로 회원가입 요청 시
        422 Unprocessable Content와 함께 nickname 필드 에러가 반환되는지 검증합니다.
    """
    invalid_nicknames = [
        "A",  # 1자 (최소 2자 미만)
        "A" * 21,  # 21자 (최대 20자 초과)
    ]

    for nickname in invalid_nicknames:
        payload = {**VALID_PAYLOAD, "nickname": nickname}
        response = await client.post("/api/v1/auth/signup", json=payload)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, (
            f"닉네임 '{nickname}'이 422를 반환해야 합니다."
        )

        response_data = response.json()
        assert response_data["status"] == 422
        assert response_data["data"][0]["field"] == "nickname"


# ---------------------------------------------------------------------------
# 약관 동의 검증
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_signup_terms_not_agreed(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422가 아니거나 에러 필드가 terms_agreed가 아닐 경우 발생

    Description:
        서비스 이용약관 미동의(terms_agreed=False) 상태로 회원가입 요청 시
        422 Unprocessable Content와 함께 terms_agreed 필드 에러가 반환되는지 검증합니다.
    """
    payload = {**VALID_PAYLOAD, "terms_agreed": False}
    response = await client.post("/api/v1/auth/signup", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    response_data = response.json()
    assert response_data["status"] == 422
    assert response_data["data"][0]["field"] == "terms_agreed"


@pytest.mark.asyncio
async def test_signup_privacy_not_agreed(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422가 아니거나 에러 필드가 privacy_agreed가 아닐 경우 발생

    Description:
        개인정보 수집 및 이용 미동의(privacy_agreed=False) 상태로 회원가입 요청 시
        422 Unprocessable Content와 함께 privacy_agreed 필드 에러가 반환되는지 검증합니다.
    """
    payload = {**VALID_PAYLOAD, "privacy_agreed": False}
    response = await client.post("/api/v1/auth/signup", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    response_data = response.json()
    assert response_data["status"] == 422
    assert response_data["data"][0]["field"] == "privacy_agreed"
