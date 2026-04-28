import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import date

from app.models.user import User
from app.core.security import verify_password


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


def _adult_birth() -> str:
    """만 20세 생년월일을 YYYY-MM-DD 문자열로 반환합니다."""
    today = date.today()
    return date(today.year - 20, today.month, today.day).isoformat()


def _minor_birth() -> str:
    """만 13세(14세 미만) 생년월일을 YYYY-MM-DD 문자열로 반환합니다."""
    today = date.today()
    return date(today.year - 13, today.month, today.day).isoformat()


# ---------------------------------------------------------------------------
# 1. 랜덤 닉네임 API 통합 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_random_nickname_integration(client_with_db: AsyncClient) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB가 연동된 비동기 HTTP 테스트 클라이언트
    Output: None
    Exception: None
    Description:
        인증되지 않은 사용자가 랜덤 닉네임 API를 호출했을 때,
        DB 중복 검증을 통과한 고유한 닉네임이 정상 반환되는지 확인합니다.
    """
    response = await client_with_db.get("/api/v1/auth/nickname/random")

    assert response.status_code == 200
    data = response.json().get("data", {})

    assert "nickname" in data
    assert type(data["nickname"]) is str
    assert len(data["nickname"]) > 0


# ---------------------------------------------------------------------------
# 2. 회원가입 API 성공 및 예외 통합 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_signup_integration_success(
    client_with_db: AsyncClient, redis: Redis, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output: None
    Exception: None
    Description:
        실제 DB에 유저가 성공적으로 적재되며,
        비밀번호가 평문이 아닌 해싱되어 저장되는지 검증합니다.
    """
    email = "success_test@example.com"
    raw_password = "StrongPassword123!"
    nickname = "포근한직박구리123"

    # 1. Redis에 이메일 인증 완료 상태 세팅
    await redis.set(f"auth:email_verified:{email}", "1", ex=1800)

    payload = {
        "email": email,
        "password": raw_password,
        "nickname": nickname,
        "birth": _adult_birth(),
        "terms_agreed": True,
        "privacy_agreed": True,
    }

    # 2. 회원가입 API 호출
    response = await client_with_db.post("/api/v1/auth/signup", json=payload)

    # 3. 응답 상태 및 토큰 발급 검증
    assert response.status_code == 201
    data = response.json()["data"]
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "Bearer"
    assert data["has_nest"] is False

    # 4. 실제 DB에 적재되었는지 검증 (가장 중요한 부분)
    stmt = select(User).where(User.email == email)
    result = await db_session.execute(stmt)
    saved_user = result.scalar_one_or_none()

    assert saved_user is not None
    assert saved_user.email == email
    assert saved_user.nickname == nickname

    # 5. 비밀번호가 단방향 암호화(Bcrypt)되어 저장되었는지 검증
    assert saved_user.password != raw_password
    assert verify_password(raw_password, saved_user.password) is True

    # 6. Redis 인증 키가 사용 후 파기되었는지 검증
    assert await redis.get(f"auth:email_verified:{email}") is None

    # 7. Redis 리프레시 토큰 화이트리스트 저장 검증
    saved_user_result = await db_session.execute(
        select(User).where(User.email == email)
    )
    saved_user = saved_user_result.scalar_one_or_none()
    stored_refresh_token = await redis.get(f"auth:refresh_token:{saved_user.id}")
    assert stored_refresh_token is not None
    assert stored_refresh_token == data["refresh_token"]


@pytest.mark.asyncio
async def test_signup_integration_fail_under_age(client_with_db: AsyncClient) -> None:
    """
    Input:
        client_with_db (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output: None
    Exception: None
    Description: 만 14세 미만 생년월일 입력 시 400 에러 발생을 검증합니다.
    """
    payload = {
        "email": "minor@example.com",
        "password": "StrongPassword123!",
        "nickname": "어린참새123",
        "birth": _minor_birth(),
        "terms_agreed": True,
        "privacy_agreed": True,
    }
    response = await client_with_db.post("/api/v1/auth/signup", json=payload)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_signup_integration_fail_unverified_email(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output: None
    Exception: None
    Description: Redis에 인증 완료 키가 없는 상태에서 가입 시도 시 401 에러 발생을 검증합니다.
    """
    payload = {
        "email": "unverified@example.com",
        "password": "StrongPassword123!",
        "nickname": "미인증오목눈이123",
        "birth": _adult_birth(),
        "terms_agreed": True,
        "privacy_agreed": True,
    }
    # Redis 세팅 없이 바로 찌름
    response = await client_with_db.post("/api/v1/auth/signup", json=payload)
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_signup_integration_fail_duplicate_email(
    client_with_db: AsyncClient, redis: Redis, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 비동기 HTTP 클라이언트
        redis (Redis): Redis 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output: None
    Exception: None
    Description:
        이미 DB에 존재하는 이메일로 가입을 시도할 경우 400 BadRequest 에러가 발생하는지 검증합니다.
    """
    email = "duplicate_email@example.com"

    # 1. 사전 데이터베이스 적재 (Mocking이 아닌 진짜 Insert)
    existing_user = User(
        email=email,
        password="hashed_password",
        nickname="기존유저닉네임",
        provider="LOCAL",
    )
    db_session.add(existing_user)
    await db_session.commit()

    # 2. Redis 인증 통과 처리
    await redis.set(f"auth:email_verified:{email}", "1", ex=1800)

    # 3. 동일한 이메일로 가입 요청
    payload = {
        "email": email,
        "password": "StrongPassword123!",
        "nickname": "새로운닉네임",
        "birth": _adult_birth(),
        "terms_agreed": True,
        "privacy_agreed": True,
    }
    response = await client_with_db.post("/api/v1/auth/signup", json=payload)

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_signup_integration_fail_invalid_password(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output: None
    Exception: None
    Description:
        Pydantic 정규식 검증(특수문자 누락 등)을 통과하지 못한 비밀번호 입력 시
        422 Unprocessable Content 에러가 발생하는지 검증합니다.
    """
    payload = {
        "email": "invalid_pw@example.com",
        "password": "passwordwithoutspecialchar123",  # 특수문자 없음
        "nickname": "테스트닉네임",
        "birth": _adult_birth(),
    }
    response = await client_with_db.post("/api/v1/auth/signup", json=payload)

    assert response.status_code == 422
    assert response.json()["data"][0]["field"] == "password"
