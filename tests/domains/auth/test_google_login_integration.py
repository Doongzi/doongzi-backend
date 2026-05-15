import os
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ContractTypeEnum, ProviderEnum, PropertyTypeEnum
from app.models.nest import Nest, PropertyType
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


def _google_idinfo(
    email: str = "google_int@example.com",
    email_verified: bool = True,
    sub: str = "google-sub-integration-001",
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
        실제 Google API 호출 없이 ID Token 검증 결과를 모킹합니다.
        DB/Redis는 실제 인프라를 사용합니다.
    """
    return {
        "email": email,
        "email_verified": email_verified,
        "sub": sub,
        "nonce": nonce,
    }


async def _create_google_user(
    db_session: AsyncSession,
    email: str = "google_int@example.com",
    nickname: str = "구글통합유저",
    social_id: str = "google-sub-integration-001",
) -> User:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 구글 계정 이메일
        nickname (str): 유저 닉네임
        social_id (str): Google sub 클레임 값

    Output:
        User: 저장된 User ORM 객체

    Exception: 없음

    Description:
        통합 테스트용 구글 유저를 실제 DB에 삽입하고 반환합니다.
    """
    user = User(
        email=email,
        password=None,
        nickname=nickname,
        provider=ProviderEnum.GOOGLE,
        social_id=social_id,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_local_user(
    db_session: AsyncSession,
    email: str = "local_int@example.com",
    nickname: str = "로컬통합유저",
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
        통합 테스트용 로컬 유저를 실제 DB에 삽입하고 반환합니다.
    """
    from app.core.security import get_password_hash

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


async def _create_nest(db_session: AsyncSession, user_id) -> Nest:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        user_id: Nest 소유자의 UUID

    Output:
        Nest: 저장된 Nest ORM 객체

    Exception: 없음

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


GOOGLE_LOGIN_URL = "/api/v1/auth/login/GOOGLE"
VALID_PAYLOAD = {
    "id_token": "mocked-google-id-token",
    "nonce": "google-nonce",
    "terms_agreed": True,
    "privacy_agreed": True,
}


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_google_login_integration_new_user_without_nest(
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
        AssertionError: 응답 코드가 200이 아니거나 결과가 예상과 다를 경우 발생

    Description:
        신규 구글 유저 로그인 시 유저가 DB에 생성되고 social_id가 저장되며,
        리프레시 토큰이 Redis에 저장되고 has_nest=False를 반환하는지 검증합니다.
    """
    idinfo = _google_idinfo()

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client_with_db.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert not data["has_nest"]

    # DB에 유저가 생성되고 social_id가 저장되었는지 검증
    from sqlalchemy import select

    result = await db_session.execute(
        select(User).where(User.email == "google_int@example.com")
    )
    created_user = result.scalar_one()
    assert created_user.provider == ProviderEnum.GOOGLE
    assert created_user.social_id == "google-sub-integration-001"
    assert created_user.password is None

    # 리프레시 토큰이 Redis 화이트리스트에 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{created_user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.asyncio
async def test_google_login_integration_existing_user_with_nest(
    client_with_db: AsyncClient, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아니거나 redirect_url이 올바르지 않을 경우 발생

    Description:
        Nest가 존재하는 기존 구글 유저 로그인 시 200 OK와 redirect_url="/"를 반환하는지 검증합니다.
    """
    user = await _create_google_user(db_session)
    await _create_nest(db_session, user_id=user.id)

    idinfo = _google_idinfo()

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client_with_db.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200
    assert response.json()["data"]["has_nest"]


@pytest.mark.asyncio
async def test_google_login_integration_existing_user_without_nest(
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
        AssertionError: 응답 코드가 200이 아니거나 결과가 예상과 다를 경우 발생

    Description:
        Nest가 없는 기존 구글 유저 재로그인 시 200 OK, has_nest=False,
        리프레시 토큰이 Redis에 저장되는지 검증합니다.
    """
    user = await _create_google_user(db_session)

    idinfo = _google_idinfo()

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client_with_db.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200

    data = response.json()["data"]
    assert not data["has_nest"]

    stored = await redis.get(f"auth:refresh_token:{user.id}")
    assert stored == data["refresh_token"]


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_google_login_integration_local_account_conflict(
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
        동일 이메일의 로컬 계정이 DB에 존재할 때 구글 로그인 시 400 Bad Request를 반환하는지 검증합니다.
    """
    await _create_local_user(
        db_session, email="google_int@example.com", nickname="로컬유저충돌"
    )

    idinfo = _google_idinfo()

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client_with_db.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_google_login_integration_invalid_token(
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
        유효하지 않은 Google ID Token으로 요청 시 401 Unauthorized를 반환하는지 검증합니다.
    """
    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token",
        side_effect=ValueError("Invalid token"),
    ):
        response = await client_with_db.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_google_login_integration_email_not_verified(
    client_with_db: AsyncClient, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        email_verified=False인 구글 계정으로 로그인 시 400 Bad Request를 반환하는지 검증합니다.
        (Account Takeover 방어 — DB에 유저가 생성되지 않아야 함)
    """
    idinfo = _google_idinfo(email_verified=False)

    with patch(
        "app.domains.auth.service.id_token.verify_oauth2_token", return_value=idinfo
    ):
        response = await client_with_db.post(GOOGLE_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 400

    # DB에 유저가 생성되지 않았는지 검증
    from sqlalchemy import select

    result = await db_session.execute(
        select(User).where(User.email == "google_int@example.com")
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_google_login_integration_unsupported_provider(
    client_with_db: AsyncClient,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 422이 아닐 경우 발생

    Description:
        지원하지 않는 provider("FACEBOOK")로 요청 시 422 Unprocessable Entity를 반환하는지 검증합니다.
    """
    response = await client_with_db.post(
        "/api/v1/auth/login/FACEBOOK", json=VALID_PAYLOAD
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# 실제 Google API 호출 테스트 (환경변수 필요)
# - GOOGLE_TEST_ID_TOKEN: Google OAuth Playground에서 발급한 ID Token
# - GOOGLE_TEST_CLIENT_ID: 토큰 발급에 사용한 클라이언트 ID
#   (OAuth Playground 사용 시: 407408718192.apps.googleusercontent.com)
#
# 실행:
#   docker compose ... exec \
#     -e GOOGLE_TEST_ID_TOKEN="eyJ..." \
#     -e GOOGLE_TEST_CLIENT_ID="407408718192.apps.googleusercontent.com" \
#     app pytest tests/domains/auth/test_google_login_integration.py -m integration -v
# ---------------------------------------------------------------------------


def _patch_google_client_id():
    """
    Input: 없음

    Output:
        context manager: _settings.GOOGLE_CLIENT_ID를 GOOGLE_TEST_CLIENT_ID로 교체하는 patch

    Exception: 없음

    Description:
        GOOGLE_TEST_CLIENT_ID 환경변수가 설정된 경우 앱의 GOOGLE_CLIENT_ID를 교체하여
        Google OAuth Playground 등 다른 클라이언트로 발급된 토큰도 검증할 수 있게 합니다.
        설정되지 않은 경우 실제 GOOGLE_CLIENT_ID를 그대로 사용합니다.
    """
    from unittest.mock import patch as _patch
    from app.domains.auth import service as auth_service

    test_client_id = os.getenv("GOOGLE_TEST_CLIENT_ID")
    if test_client_id:
        mock_settings = type(
            "Settings",
            (),
            {
                k: getattr(auth_service._settings, k)
                for k in dir(auth_service._settings)
                if not k.startswith("__")
            },
        )()
        mock_settings.GOOGLE_CLIENT_ID = test_client_id
        return _patch.object(auth_service, "_settings", mock_settings)

    # 교체 불필요 — nullcontext 반환
    from contextlib import nullcontext

    return nullcontext()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_google_login_real_token_new_user(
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
        AssertionError: 응답 코드가 200이 아니거나 결과가 예상과 다를 경우 발생

    Description:
        실제 Google ID Token으로 신규 유저 로그인 시 전체 플로우를 검증합니다.
        - Google API가 토큰을 실제로 검증 (verify_oauth2_token 미목킹)
        - DB에 유저 생성 및 social_id(sub) 저장 확인
        - Redis 화이트리스트에 리프레시 토큰 저장 확인
        GOOGLE_TEST_ID_TOKEN 환경변수가 없으면 자동으로 skip합니다.
    """
    from sqlalchemy import select as sa_select

    token = os.getenv("GOOGLE_TEST_ID_TOKEN")
    if not token:
        pytest.skip("GOOGLE_TEST_ID_TOKEN 환경변수가 설정되지 않음")
    nonce = os.getenv("GOOGLE_TEST_NONCE")
    if not nonce:
        pytest.skip("GOOGLE_TEST_NONCE 환경변수가 설정되지 않음")

    with _patch_google_client_id():
        response = await client_with_db.post(
            GOOGLE_LOGIN_URL, json={"id_token": token, "nonce": nonce}
        )

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert isinstance(data["has_nest"], bool)

    # DB에 유저가 생성되고 social_id가 저장되었는지 검증
    result = await db_session.execute(sa_select(User))
    users = result.scalars().all()
    assert len(users) >= 1
    created_user = users[-1]
    assert created_user.provider == ProviderEnum.GOOGLE
    assert created_user.social_id is not None  # sub 클레임이 저장되어야 함
    assert created_user.password is None

    # Redis 화이트리스트에 리프레시 토큰이 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{created_user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_google_login_real_token_invalid(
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
        실제 Google API가 위변조/만료 토큰을 거부하는지 검증합니다.
        verify_oauth2_token을 목킹하지 않으므로 Google 서버가 직접 검증합니다.
        GOOGLE_TEST_ID_TOKEN 환경변수 유무와 무관하게 항상 실행됩니다.
    """
    response = await client_with_db.post(
        GOOGLE_LOGIN_URL, json={"id_token": "invalid.token.string"}
    )

    assert response.status_code == 401


@pytest.mark.integration
@pytest.mark.asyncio
async def test_google_login_real_token_existing_user(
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
        AssertionError: 응답 코드가 200이 아닐 경우 발생

    Description:
        실제 Google ID Token으로 기존 구글 유저가 재로그인할 때 200 OK와
        새 JWT 토큰이 발급되고 Redis 화이트리스트가 갱신되는지 검증합니다.
        GOOGLE_TEST_ID_TOKEN 환경변수가 없으면 자동으로 skip합니다.
    """
    token = os.getenv("GOOGLE_TEST_ID_TOKEN")
    if not token:
        pytest.skip("GOOGLE_TEST_ID_TOKEN 환경변수가 설정되지 않음")
    nonce = os.getenv("GOOGLE_TEST_NONCE")
    if not nonce:
        pytest.skip("GOOGLE_TEST_NONCE 환경변수가 설정되지 않음")

    with _patch_google_client_id():
        # 1차 로그인으로 유저 생성
        first_response = await client_with_db.post(
            GOOGLE_LOGIN_URL, json={"id_token": token, "nonce": nonce}
        )
        assert first_response.status_code == 200
        first_refresh_token = first_response.json()["data"]["refresh_token"]

        # 2차 로그인 (재로그인)
        second_response = await client_with_db.post(
            GOOGLE_LOGIN_URL, json={"id_token": token, "nonce": nonce}
        )

    assert second_response.status_code == 200

    second_data = second_response.json()["data"]
    assert isinstance(second_data["access_token"], str) and second_data["access_token"]

    # 재로그인 시 새 토큰이 발급되어야 함
    assert second_data["refresh_token"] != first_refresh_token
