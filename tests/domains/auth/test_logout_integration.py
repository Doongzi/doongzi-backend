import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, create_refresh_token
from app.core.security import get_password_hash
from app.models.enums import ProviderEnum
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


def _make_auth_headers(user_id: str) -> dict:
    """
    Input:
        user_id (str): 토큰에 담을 유저 UUID 문자열

    Output:
        dict: Authorization Bearer 헤더

    Exception: 없음

    Description:
        유효한 액세스 토큰을 생성하여 Authorization 헤더 딕셔너리로 반환합니다.
    """
    token = create_access_token({"sub": user_id})
    return {"Authorization": f"Bearer {token}"}


async def _create_local_user(
    db_session: AsyncSession,
    email: str = "logout_int@example.com",
    nickname: str = "로그아웃테스트유저",
) -> User:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 유저 이메일
        nickname (str): 유저 닉네임

    Output:
        User: 저장된 User ORM 객체

    Exception: 없음

    Description:
        통합 테스트용 유저를 실제 DB에 삽입하고 반환합니다.
    """
    user = User(
        email=email,
        password=get_password_hash("Password123!"),
        nickname=nickname,
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


# ---------------------------------------------------------------------------
# 통합 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_logout_integration_success(
    client_with_db: AsyncClient, redis, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        redis: 테스트 격리용 Redis 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 Redis 키가 남아있을 경우 발생

    Description:
        Redis에 리프레시 토큰을 사전 등록한 뒤 로그아웃 요청 시
        200 OK를 반환하고 Redis에서 키가 실제로 삭제되는지 검증합니다.
    """
    user = await _create_local_user(db_session)
    user_id = str(user.id)

    # Redis 화이트리스트에 리프레시 토큰 사전 등록
    refresh_token = create_refresh_token({"sub": user_id})
    await redis.set(f"auth:refresh_token:{user_id}", refresh_token, ex=604800)

    response = await client_with_db.post(
        "/api/v1/auth/logout",
        headers=_make_auth_headers(user_id),
    )

    assert response.status_code == 200
    assert response.json()["data"]["logged_out"] is True

    # Redis에서 실제로 삭제되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{user_id}")
    assert stored is None


@pytest.mark.asyncio
async def test_logout_integration_then_refresh_fails(
    client_with_db: AsyncClient, redis, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        redis: 테스트 격리용 Redis 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 로그아웃 후 재발급 요청이 200을 반환할 경우 발생

    Description:
        로그아웃 후 기존 리프레시 토큰으로 재발급을 시도하면 401을 반환하는지 검증합니다.
        로그아웃이 실질적으로 토큰을 무효화하는지 확인하는 핵심 통합 테스트입니다.
    """
    user = await _create_local_user(
        db_session, email="logout_refresh@example.com", nickname="로그아웃재발급테스터"
    )
    user_id = str(user.id)

    # Redis에 리프레시 토큰 등록
    refresh_token = create_refresh_token({"sub": user_id})
    await redis.set(f"auth:refresh_token:{user_id}", refresh_token, ex=604800)

    # 로그아웃
    await client_with_db.post(
        "/api/v1/auth/logout",
        headers=_make_auth_headers(user_id),
    )

    # 로그아웃 후 기존 리프레시 토큰으로 재발급 시도 → 401
    response = await client_with_db.post(
        "/api/v1/auth/token/refresh",
        json={"refresh_token": refresh_token},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_logout_integration_idempotent(
    client_with_db: AsyncClient, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        Redis에 키가 없는 상태(이미 만료·로그아웃)에서 로그아웃을 재요청해도
        200 OK를 반환하는지 검증합니다. (멱등성)
    """
    user = await _create_local_user(
        db_session, email="logout_idem@example.com", nickname="멱등성테스터"
    )
    user_id = str(user.id)

    # Redis에 키 없이 바로 로그아웃 요청
    response = await client_with_db.post(
        "/api/v1/auth/logout",
        headers=_make_auth_headers(user_id),
    )

    assert response.status_code == 200
    assert response.json()["data"]["logged_out"] is True
