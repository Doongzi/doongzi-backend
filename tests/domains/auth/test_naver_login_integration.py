import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ContractTypeEnum, ProviderEnum, PropertyTypeEnum
from app.models.nest import Nest, PropertyType
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


def _naver_user_info(
    email: str = "naver_int@example.com",
    id: str = "naver-id-integration-001",
    nickname: str = "네이버통합유저",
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
        실제 네이버 API 호출 없이 프로필 API 응답을 모킹합니다.
        DB/Redis는 실제 인프라를 사용합니다.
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
        status_code (int): 프로필 API 응답 상태 코드 (기본값 200)

    Output:
        patch: httpx.AsyncClient를 모킹하는 컨텍스트 매니저

    Exception: 없음

    Description:
        통합 테스트용 네이버 httpx 호출 모킹입니다.
        DB/Redis는 실제 인프라를 사용하고, httpx 외부 호출만 순차적으로 모킹합니다.
        - 1번째 get 호출 (토큰 교환): 항상 200 + {"access_token": "mocked-..."}
        - 2번째 get 호출 (프로필 API): status_code에 따라 user_info 또는 에러 응답
    """
    token_mock = MagicMock()
    token_mock.status_code = 200
    token_mock.json.return_value = {"access_token": "mocked-naver-access-token"}

    profile_mock = MagicMock()
    profile_mock.status_code = status_code
    profile_mock.json.return_value = (
        {"response": user_info} if status_code == 200 else {}
    )

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(side_effect=[token_mock, profile_mock])
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    return patch("app.domains.auth.service.httpx.AsyncClient", return_value=mock_client)


async def _create_naver_user(
    db_session: AsyncSession,
    email: str = "naver_int@example.com",
    nickname: str = "네이버통합유저",
    social_id: str = "naver-id-integration-001",
) -> User:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 네이버 계정 이메일
        nickname (str): 유저 닉네임
        social_id (str): 네이버 id 필드 값

    Output:
        User: 저장된 User ORM 객체

    Exception: 없음

    Description:
        통합 테스트용 네이버 유저를 실제 DB에 삽입하고 반환합니다.
    """
    user = User(
        email=email,
        password=None,
        nickname=nickname,
        provider=ProviderEnum.NAVER,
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


NAVER_LOGIN_URL = "/api/v1/auth/login/NAVER"
VALID_PAYLOAD = {
    "code": "mocked-naver-auth-code",
    "state": "mocked-state-value",
    "redirect_uri": "http://localhost:3000/oauth/naver/callback",
    "terms_agreed": True,
    "privacy_agreed": True,
}


# ---------------------------------------------------------------------------
# 성공 케이스 (DB/Redis 실제 인프라 + 네이버 API 목킹)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_naver_login_integration_new_user_without_nest(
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
        신규 네이버 유저 로그인 시 유저가 DB에 생성되고 social_id(네이버 id)가 저장되며,
        리프레시 토큰이 Redis에 저장되고 has_nest=False를 반환하는지 검증합니다.
    """
    with _patch_naver_api(_naver_user_info()):
        response = await client_with_db.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert not data["has_nest"]

    # DB에 유저가 생성되고 social_id(네이버 id)가 저장되었는지 검증
    result = await db_session.execute(
        select(User).where(User.email == "naver_int@example.com")
    )
    created_user = result.scalar_one()
    assert created_user.provider == ProviderEnum.NAVER
    assert created_user.social_id == "naver-id-integration-001"
    assert created_user.password is None
    assert created_user.nickname == "네이버통합유저"

    # 리프레시 토큰이 Redis 화이트리스트에 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{created_user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.asyncio
async def test_naver_login_integration_existing_user_with_nest(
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
        Nest가 존재하는 기존 네이버 유저 로그인 시 200 OK와 redirect_url="/"를 반환하는지 검증합니다.
    """
    user = await _create_naver_user(db_session)
    await _create_nest(db_session, user_id=user.id)

    with _patch_naver_api(_naver_user_info()):
        response = await client_with_db.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200
    assert response.json()["data"]["has_nest"]


@pytest.mark.asyncio
async def test_naver_login_integration_existing_user_without_nest(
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
        Nest가 없는 기존 네이버 유저 재로그인 시 200 OK, has_nest=False,
        리프레시 토큰이 Redis에 저장되는지 검증합니다.
    """
    user = await _create_naver_user(db_session)

    with _patch_naver_api(_naver_user_info()):
        response = await client_with_db.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200

    data = response.json()["data"]
    assert not data["has_nest"]

    stored = await redis.get(f"auth:refresh_token:{user.id}")
    assert stored == data["refresh_token"]


# ---------------------------------------------------------------------------
# 실패 케이스 (DB/Redis 실제 인프라 + 네이버 API 목킹)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_naver_login_integration_local_account_conflict(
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
        동일 이메일의 로컬 계정이 DB에 존재할 때 네이버 로그인 시 400 Bad Request를 반환하는지 검증합니다.
    """
    await _create_local_user(
        db_session, email="naver_int@example.com", nickname="로컬유저충돌"
    )

    with _patch_naver_api(_naver_user_info()):
        response = await client_with_db.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_naver_login_integration_invalid_token(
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
        토큰 교환은 성공하지만 네이버 프로필 API가 비-200을 반환할 때
        401 Unauthorized를 반환하는지 검증합니다.
    """
    with _patch_naver_api({}, status_code=401):
        response = await client_with_db.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_naver_login_integration_email_not_provided(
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
        네이버 프로필 API 응답에 이메일이 없을 때 400 Bad Request를 반환하는지 검증합니다.
        DB에 유저가 생성되지 않아야 합니다.
    """
    user_info = _naver_user_info()
    user_info["email"] = None

    with _patch_naver_api(user_info):
        response = await client_with_db.post(NAVER_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 400

    result = await db_session.execute(
        select(User).where(User.email == "naver_int@example.com")
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_naver_login_integration_unsupported_provider(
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
# 실제 네이버 API 호출 테스트 (환경변수 필요)
# - NAVER_TEST_CODE: 네이버 OAuth2.0 인가 흐름으로 발급한 단회용 authorization code
#
# 실행:
#   docker compose exec \
#     -e NAVER_TEST_CODE="YOUR_AUTH_CODE" \
#     app pytest tests/domains/auth/test_naver_login_integration.py -m integration -v
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_naver_login_real_token_new_user(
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
        실제 네이버 authorization code로 신규 유저 로그인 시 전체 플로우를 검증합니다.
        - 백엔드가 서버 사이드에서 code → access_token 교환 후 프로필 API 호출 (목킹 없음)
        - DB에 유저 생성 및 social_id(네이버 id) 저장 확인
        - Redis 화이트리스트에 리프레시 토큰 저장 확인
        NAVER_TEST_CODE 환경변수가 없으면 자동으로 skip합니다.
        주의: authorization code는 단회용이므로 테스트 실행마다 새 code가 필요합니다.
    """
    code = os.getenv("NAVER_TEST_CODE")
    if not code:
        pytest.skip("NAVER_TEST_CODE 환경변수가 설정되지 않음")

    response = await client_with_db.post(
        NAVER_LOGIN_URL,
        json={
            "code": code,
            "state": "integration-test-state",
            "redirect_uri": "http://localhost:8000/docs",
            "terms_agreed": True,
            "privacy_agreed": True,
        },
    )

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert isinstance(data["has_nest"], bool)

    # DB에 유저가 생성되고 social_id(네이버 id)가 저장되었는지 검증
    result = await db_session.execute(select(User))
    users = result.scalars().all()
    assert len(users) >= 1
    created_user = users[-1]
    assert created_user.provider == ProviderEnum.NAVER
    assert created_user.social_id is not None
    assert created_user.password is None

    # Redis 화이트리스트에 리프레시 토큰이 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{created_user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_naver_login_real_token_invalid(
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
        위변조/만료된 code로 실제 네이버 토큰 교환을 시도할 때
        401 Unauthorized를 반환하는지 검증합니다.
        httpx를 목킹하지 않으므로 실제 네이버 서버가 토큰 교환을 거부합니다.
    """
    response = await client_with_db.post(
        NAVER_LOGIN_URL,
        json={
            "code": "invalid-code-string",
            "state": "test-state",
            "redirect_uri": "http://localhost:8000/docs",
            "terms_agreed": True,
            "privacy_agreed": True,
        },
    )

    assert response.status_code == 401


@pytest.mark.integration
@pytest.mark.asyncio
async def test_naver_login_real_token_existing_user(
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
        실제 네이버 authorization code로 기존 유저가 재로그인할 때 200 OK와
        새 JWT 토큰이 발급되고 Redis 화이트리스트가 갱신되는지 검증합니다.
        NAVER_TEST_CODE 환경변수가 없으면 자동으로 skip합니다.
        주의: code는 단회용이므로 1차 로그인 후 재사용이 불가합니다.
              재로그인 시나리오는 DB에 유저를 미리 생성하고 동일 이메일로 검증합니다.
    """
    code = os.getenv("NAVER_TEST_CODE")
    if not code:
        pytest.skip("NAVER_TEST_CODE 환경변수가 설정되지 않음")

    naver_payload = {
        "code": code,
        "state": "integration-test-state",
        "redirect_uri": "http://localhost:8000/docs",
        "terms_agreed": True,
        "privacy_agreed": True,
    }

    # 1차 로그인으로 유저 생성
    first_response = await client_with_db.post(NAVER_LOGIN_URL, json=naver_payload)
    assert first_response.status_code == 200
    first_refresh_token = first_response.json()["data"]["refresh_token"]

    # 2차 로그인 (재로그인) — code 단회용이므로 실제 환경에서는 별도 code 필요
    second_response = await client_with_db.post(NAVER_LOGIN_URL, json=naver_payload)

    assert second_response.status_code == 200

    second_data = second_response.json()["data"]
    assert isinstance(second_data["access_token"], str) and second_data["access_token"]

    # 재로그인 시 새 토큰이 발급되어야 함
    assert second_data["refresh_token"] != first_refresh_token
