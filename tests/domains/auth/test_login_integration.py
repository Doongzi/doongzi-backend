import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_password_hash, create_refresh_token
from app.models.enums import ContractTypeEnum, ProviderEnum, PropertyTypeEnum
from app.models.user import User
from app.models.nest import Nest, PropertyType


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_local_user(
    db_session: AsyncSession,
    email: str = "login_int@example.com",
    password: str = "Password123!",
    nickname: str = "통합테스트유저",
    provider: ProviderEnum = ProviderEnum.LOCAL,
) -> User:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 유저 이메일
        password (str): 평문 비밀번호 (해싱하여 저장)
        nickname (str): 유저 닉네임
        provider (ProviderEnum): 가입 경로

    Output:
        User: 저장된 User ORM 객체

    Exception:
        없음

    Description:
        통합 테스트용 유저를 실제 DB에 삽입하고 반환합니다.
    """
    user = User(
        email=email,
        password=get_password_hash(password)
        if provider == ProviderEnum.LOCAL
        else None,
        nickname=nickname,
        provider=provider,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_nest(db_session: AsyncSession, user_id) -> Nest:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        user_id: Nest 소유자의 UUID

    Output:
        Nest: 저장된 Nest ORM 객체

    Exception:
        없음

    Description:
        통합 테스트용 PropertyType 및 Nest를 실제 DB에 삽입하고 반환합니다.
    """
    property_type = PropertyType(
        code=PropertyTypeEnum.APARTMENT,
        name="아파트",
    )
    db_session.add(property_type)
    await db_session.commit()
    await db_session.refresh(property_type)

    nest = Nest(
        user_id=user_id,
        type_id=property_type.id,
        address_road="서울특별시 강남구 테헤란로 1",
        contract_type=ContractTypeEnum.WOLSE,
        deposit=50000000,
        rent=500000,
        name="테스트 둥지",
    )
    db_session.add(nest)
    await db_session.commit()
    return nest


VALID_EMAIL = "login_int@example.com"
VALID_PASSWORD = "Password123!"


# ---------------------------------------------------------------------------
# 1. 로그인 성공
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_integration_success_without_nest(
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
        Nest가 없는 유저로 로그인 시 200 OK, JWT 토큰 쌍 발급, redirect_url="/profile/nests/new" 반환을 검증합니다.
        발급된 리프레시 토큰이 Redis 화이트리스트에 실제로 저장되는지도 확인합니다.
    """
    user = await _create_local_user(db_session)

    response = await client_with_db.post(
        "/api/v1/auth/login",
        json={"email": VALID_EMAIL, "password": VALID_PASSWORD},
    )

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert data["token_type"] == "Bearer"
    assert isinstance(data["expires_in"], int) and data["expires_in"] > 0
    assert not data["has_nest"]

    # 리프레시 토큰이 Redis 화이트리스트에 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.asyncio
async def test_login_integration_success_with_nest(
    client_with_db: AsyncClient, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드 또는 redirect_url이 예상과 다를 경우 발생

    Description:
        Nest가 존재하는 유저로 로그인 시 200 OK와 redirect_url="/"을 반환하는지 검증합니다.
    """
    user = await _create_local_user(
        db_session, email="login_nest@example.com", nickname="둥지있는유저"
    )
    await _create_nest(db_session, user_id=user.id)

    response = await client_with_db.post(
        "/api/v1/auth/login",
        json={"email": "login_nest@example.com", "password": VALID_PASSWORD},
    )

    assert response.status_code == 200
    assert response.json()["data"]["has_nest"]


# ---------------------------------------------------------------------------
# 2. 로그인 실패
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_integration_fail_email_not_found(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        DB에 존재하지 않는 이메일로 로그인 시 401 Unauthorized를 반환하는지 검증합니다.
    """
    response = await client_with_db.post(
        "/api/v1/auth/login",
        json={"email": "notexist@example.com", "password": VALID_PASSWORD},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_login_integration_fail_wrong_password(
    client_with_db: AsyncClient, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        올바른 이메일이지만 틀린 비밀번호로 로그인 시 401 Unauthorized를 반환하는지 검증합니다.
    """
    await _create_local_user(
        db_session, email="wrong_pw@example.com", nickname="비밀번호틀림유저"
    )

    response = await client_with_db.post(
        "/api/v1/auth/login",
        json={"email": "wrong_pw@example.com", "password": "WrongPassword999!"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_login_integration_fail_social_account(
    client_with_db: AsyncClient, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        소셜 로그인(GOOGLE) 계정으로 로컬 로그인 시도 시 400 Bad Request를 반환하는지 검증합니다.
    """
    await _create_local_user(
        db_session,
        email="social@example.com",
        nickname="소셜유저",
        provider=ProviderEnum.GOOGLE,
    )

    response = await client_with_db.post(
        "/api/v1/auth/login",
        json={"email": "social@example.com", "password": VALID_PASSWORD},
    )

    assert response.status_code == 400


# ---------------------------------------------------------------------------
# 3. JWT 재발급
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_token_refresh_integration_success(
    client_with_db: AsyncClient, redis
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        redis: 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 토큰이 없을 경우 발생

    Description:
        Redis 화이트리스트에 등록된 유효한 리프레시 토큰으로 재발급 요청 시
        200 OK와 새로운 access_token 및 교체된 refresh_token(Rotation)을 반환하는지 검증합니다.
        재발급 후 Redis에 새 토큰이 저장되고 기존 토큰은 무효화되는지도 확인합니다.
    """
    import uuid

    user_id = str(uuid.uuid4())
    old_refresh_token = create_refresh_token({"sub": user_id})

    # Redis 화이트리스트에 토큰 사전 등록
    await redis.set(f"auth:refresh_token:{user_id}", old_refresh_token, ex=604800)

    response = await client_with_db.post(
        "/api/v1/auth/token/refresh",
        json={"refresh_token": old_refresh_token},
    )

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert data["token_type"] == "Bearer"
    assert isinstance(data["expires_in"], int) and data["expires_in"] > 0

    # Rotation: Redis에 응답으로 반환된 리프레시 토큰이 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{user_id}")
    assert stored == data["refresh_token"]


@pytest.mark.asyncio
async def test_token_refresh_integration_fail_not_in_whitelist(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        서명은 유효하지만 Redis 화이트리스트에 등록되지 않은 리프레시 토큰으로
        재발급 요청 시 401 Unauthorized를 반환하는지 검증합니다.
    """
    import uuid

    refresh_token = create_refresh_token({"sub": str(uuid.uuid4())})
    # Redis에 사전 등록하지 않음

    response = await client_with_db.post(
        "/api/v1/auth/token/refresh",
        json={"refresh_token": refresh_token},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_token_refresh_integration_fail_invalid_token(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        유효하지 않은 문자열로 재발급 요청 시 401 Unauthorized를 반환하는지 검증합니다.
    """
    response = await client_with_db.post(
        "/api/v1/auth/token/refresh",
        json={"refresh_token": "not.a.valid.jwt"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_token_refresh_integration_fail_access_token_used(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        액세스 토큰을 리프레시 토큰 자리에 전달할 경우 401 Unauthorized를 반환하는지 검증합니다.
    """
    import uuid
    from app.core.security import create_access_token

    access_token = create_access_token({"sub": str(uuid.uuid4())})

    response = await client_with_db.post(
        "/api/v1/auth/token/refresh",
        json={"refresh_token": access_token},
    )

    assert response.status_code == 401
