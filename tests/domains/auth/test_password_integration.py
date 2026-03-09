import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_password_hash, verify_password, create_refresh_token
from app.models.enums import ProviderEnum
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_local_user(
    db_session: AsyncSession,
    email: str = "reset_int@example.com",
    password: str = "OldPassword123!",
    nickname: str = "비번재설정유저",
) -> User:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 유저 이메일
        password (str): 평문 비밀번호 (해싱하여 저장)
        nickname (str): 유저 닉네임

    Output:
        User: 저장된 User ORM 객체

    Exception:
        없음

    Description:
        통합 테스트용 로컬 유저를 실제 DB에 삽입하고 반환합니다.
    """
    user = User(
        email=email,
        password=get_password_hash(password),
        nickname=nickname,
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


VALID_EMAIL = "reset_int@example.com"
OLD_PASSWORD = "OldPassword123!"
NEW_PASSWORD = "NewPassword456@"


# ---------------------------------------------------------------------------
# 1. 재설정 성공
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_password_reset_integration_success(
    client_with_db: AsyncClient, db_session: AsyncSession, redis
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        redis: 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드 또는 응답 데이터가 예상과 다를 경우 발생

    Description:
        유효한 토큰으로 비밀번호 재설정 시 200 OK, DB 비밀번호 해시 변경,
        Redis 토큰 삭제를 모두 검증합니다.
    """
    user = await _create_local_user(db_session)
    token = str(uuid.uuid4())
    await redis.set(f"auth:password_reset:{VALID_EMAIL}", token, ex=1800)

    response = await client_with_db.post(
        "/api/v1/auth/password/reset",
        json={"email": VALID_EMAIL, "token": token, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 200
    assert response.json()["data"]["password_updated"] is True

    # DB 비밀번호 해시가 변경되었는지 검증
    await db_session.refresh(user)
    assert verify_password(NEW_PASSWORD, user.password)
    assert not verify_password(OLD_PASSWORD, user.password)

    # Redis 토큰이 삭제되었는지 검증
    stored = await redis.get(f"auth:password_reset:{VALID_EMAIL}")
    assert stored is None


@pytest.mark.asyncio
async def test_password_reset_integration_token_single_use(
    client_with_db: AsyncClient, db_session: AsyncSession, redis
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        redis: 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 두 번째 요청 응답 코드가 404가 아닐 경우 발생

    Description:
        재설정 성공 후 동일 토큰으로 재시도 시 404 Not Found를 반환하는지 검증합니다.
        (토큰 단일 사용 보장)
    """
    await _create_local_user(
        db_session, email="reset_reuse@example.com", nickname="토큰재사용유저"
    )
    token = str(uuid.uuid4())
    await redis.set("auth:password_reset:reset_reuse@example.com", token, ex=1800)

    # 첫 번째 요청 — 성공
    first_response = await client_with_db.post(
        "/api/v1/auth/password/reset",
        json={
            "email": "reset_reuse@example.com",
            "token": token,
            "new_password": NEW_PASSWORD,
        },
    )
    assert first_response.status_code == 200

    # 두 번째 요청 — 토큰 삭제되어 404
    second_response = await client_with_db.post(
        "/api/v1/auth/password/reset",
        json={
            "email": "reset_reuse@example.com",
            "token": token,
            "new_password": "AnotherPass789#",
        },
    )
    assert second_response.status_code == 404


# ---------------------------------------------------------------------------
# 2. 재설정 실패
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_password_reset_integration_token_not_found(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생

    Description:
        Redis에 토큰이 없을 때 404 Not Found를 반환하는지 검증합니다.
    """
    response = await client_with_db.post(
        "/api/v1/auth/password/reset",
        json={
            "email": "notoken@example.com",
            "token": str(uuid.uuid4()),
            "new_password": NEW_PASSWORD,
        },
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_password_reset_integration_token_mismatch(
    client_with_db: AsyncClient, redis
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        redis: 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        Redis에 저장된 토큰과 다른 토큰으로 요청 시 401 Unauthorized를 반환하는지 검증합니다.
    """
    email = "mismatch@example.com"
    await redis.set(f"auth:password_reset:{email}", str(uuid.uuid4()), ex=1800)

    response = await client_with_db.post(
        "/api/v1/auth/password/reset",
        json={
            "email": email,
            "token": str(uuid.uuid4()),  # 저장된 토큰과 다른 값
            "new_password": NEW_PASSWORD,
        },
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_password_reset_integration_invalidates_existing_session(
    client_with_db: AsyncClient, db_session: AsyncSession, redis
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        redis: 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 비밀번호 재설정 후 기존 refresh token으로 재발급이 가능한 경우 발생

    Description:
        비밀번호 재설정 성공 후 기존 refresh token이 Redis 화이트리스트에서 삭제되어
        토큰 재발급(/token/refresh)이 401로 차단되는지 검증합니다.
        (공격자가 이전 세션의 refresh token을 보유해도 계속 사용 불가함을 보장)
    """
    user = await _create_local_user(
        db_session,
        email="session_invalidate@example.com",
        nickname="세션무효화테스트유저",
    )

    # 비밀번호 재설정 전 로그인 상태 시뮬레이션: refresh token을 화이트리스트에 등록
    old_refresh_token = create_refresh_token({"sub": str(user.id)})
    await redis.set(f"auth:refresh_token:{user.id}", old_refresh_token, ex=604800)

    # 비밀번호 재설정 수행
    reset_token = str(uuid.uuid4())
    await redis.set(
        "auth:password_reset:session_invalidate@example.com", reset_token, ex=1800
    )
    reset_response = await client_with_db.post(
        "/api/v1/auth/password/reset",
        json={
            "email": "session_invalidate@example.com",
            "token": reset_token,
            "new_password": "NewSecurePass1@",
        },
    )
    assert reset_response.status_code == 200

    # 기존 refresh token이 화이트리스트에서 삭제되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{user.id}")
    assert stored is None

    # 기존 refresh token으로 재발급 시도 시 401 반환 검증
    reissue_response = await client_with_db.post(
        "/api/v1/auth/token/refresh",
        json={"refresh_token": old_refresh_token},
    )
    assert reissue_response.status_code == 401
