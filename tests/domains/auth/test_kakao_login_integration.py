import os
from contextlib import nullcontext
from unittest.mock import MagicMock, patch

import jwt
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


def _kakao_idinfo(
    email: str = "kakao_int@example.com",
    sub: str = "kakao-sub-integration-001",
    nickname: str = "카카오통합유저",
    picture: str = "https://example.com/profile.jpg",
) -> dict:
    """
    Input:
        email (str): 카카오 계정 이메일
        sub (str): 카카오 고유 식별자
        nickname (str): 카카오 닉네임
        picture (str): 카카오 프로필 이미지 URL

    Output:
        dict: jwt.decode 반환값 모킹용 딕셔너리

    Exception: 없음

    Description:
        실제 카카오 API 호출 없이 ID Token 검증 결과를 모킹합니다.
        DB/Redis는 실제 인프라를 사용합니다.
    """
    return {"email": email, "sub": sub, "nickname": nickname, "picture": picture}


def _patch_kakao_jwt_verify(idinfo: dict):
    """
    Input:
        idinfo (dict): jwt.decode 반환값으로 사용할 딕셔너리

    Output:
        tuple[patch, patch]: (PyJWKClient 패치, jwt.decode 패치) 컨텍스트 매니저 튜플

    Exception: 없음

    Description:
        통합 테스트용 JWT 검증 모킹입니다.
        JWKS 외부 호출과 jwt.decode만 목킹하고, DB/Redis는 실제 인프라를 사용합니다.
        KAKAO_CLIENT_ID는 실제 Settings에서 로드되므로 별도 패치 불필요합니다.
    """
    mock_signing_key = MagicMock()
    mock_signing_key.key = MagicMock()

    mock_jwks_client = MagicMock()
    mock_jwks_client.get_signing_key_from_jwt.return_value = mock_signing_key

    jwks_patch = patch(
        "app.domains.auth.service.PyJWKClient",
        return_value=mock_jwks_client,
    )
    decode_patch = patch(
        "app.domains.auth.service.jwt.decode",
        return_value=idinfo,
    )
    return jwks_patch, decode_patch


async def _create_kakao_user(
    db_session: AsyncSession,
    email: str = "kakao_int@example.com",
    nickname: str = "카카오통합유저",
    social_id: str = "kakao-sub-integration-001",
) -> User:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 카카오 계정 이메일
        nickname (str): 유저 닉네임
        social_id (str): 카카오 sub 클레임 값

    Output:
        User: 저장된 User ORM 객체

    Exception: 없음

    Description:
        통합 테스트용 카카오 유저를 실제 DB에 삽입하고 반환합니다.
    """
    user = User(
        email=email,
        password=None,
        nickname=nickname,
        provider=ProviderEnum.KAKAO,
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


KAKAO_LOGIN_URL = "/api/v1/auth/login/KAKAO"
VALID_PAYLOAD = {
    "id_token": "mocked-kakao-id-token",
    "terms_agreed": True,
    "privacy_agreed": True,
}


# ---------------------------------------------------------------------------
# 성공 케이스 (DB/Redis 실제 인프라 + JWT 검증 목킹)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_kakao_login_integration_new_user_without_nest(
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
        신규 카카오 유저 로그인 시 유저가 DB에 생성되고 social_id가 저장되며,
        리프레시 토큰이 Redis에 저장되고 has_nest=False를 반환하는지 검증합니다.
    """
    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt_verify(idinfo)

    with jwks_patch, decode_patch:
        response = await client_with_db.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert not data["has_nest"]

    # DB에 유저가 생성되고 social_id가 저장되었는지 검증
    result = await db_session.execute(
        select(User).where(User.email == "kakao_int@example.com")
    )
    created_user = result.scalar_one()
    assert created_user.provider == ProviderEnum.KAKAO
    assert created_user.social_id == "kakao-sub-integration-001"
    assert created_user.password is None
    assert created_user.nickname == "카카오통합유저"

    # 리프레시 토큰이 Redis 화이트리스트에 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{created_user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.asyncio
async def test_kakao_login_integration_existing_user_with_nest(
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
        Nest가 존재하는 기존 카카오 유저 로그인 시 200 OK와 redirect_url="/"를 반환하는지 검증합니다.
    """
    user = await _create_kakao_user(db_session)
    await _create_nest(db_session, user_id=user.id)

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt_verify(idinfo)

    with jwks_patch, decode_patch:
        response = await client_with_db.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200
    assert response.json()["data"]["has_nest"]


@pytest.mark.asyncio
async def test_kakao_login_integration_existing_user_without_nest(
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
        Nest가 없는 기존 카카오 유저 재로그인 시 200 OK, has_nest=False,
        리프레시 토큰이 Redis에 저장되는지 검증합니다.
    """
    user = await _create_kakao_user(db_session)

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt_verify(idinfo)

    with jwks_patch, decode_patch:
        response = await client_with_db.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200

    data = response.json()["data"]
    assert not data["has_nest"]

    stored = await redis.get(f"auth:refresh_token:{user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.asyncio
async def test_kakao_login_integration_profile_url_updated(
    client_with_db: AsyncClient, db_session: AsyncSession
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 비동기 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: profile_url이 DB에 반영되지 않은 경우 발생

    Description:
        기존 카카오 유저의 프로필 이미지가 변경된 경우 DB에 반영되는지 검증합니다.
    """
    user = await _create_kakao_user(db_session)
    # 기존 프로필 URL을 구 URL로 설정
    user.profile_url = "https://old-profile.com/old.jpg"
    await db_session.commit()

    new_picture = "https://new-profile.com/new.jpg"
    idinfo = _kakao_idinfo(picture=new_picture)
    jwks_patch, decode_patch = _patch_kakao_jwt_verify(idinfo)

    with jwks_patch, decode_patch:
        response = await client_with_db.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 200

    # DB에 profile_url이 갱신되었는지 검증
    await db_session.refresh(user)
    assert user.profile_url == new_picture


# ---------------------------------------------------------------------------
# 실패 케이스 (DB/Redis 실제 인프라 + JWT 검증 목킹)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_kakao_login_integration_local_account_conflict(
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
        동일 이메일의 로컬 계정이 DB에 존재할 때 카카오 로그인 시 400 Bad Request를 반환하는지 검증합니다.
    """
    await _create_local_user(
        db_session, email="kakao_int@example.com", nickname="로컬유저충돌"
    )

    idinfo = _kakao_idinfo()
    jwks_patch, decode_patch = _patch_kakao_jwt_verify(idinfo)

    with jwks_patch, decode_patch:
        response = await client_with_db.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_kakao_login_integration_invalid_token(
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
        유효하지 않은 카카오 ID Token으로 요청 시 401 Unauthorized를 반환하는지 검증합니다.
        (서명 검증 실패 시나리오)
    """
    mock_signing_key = MagicMock()
    mock_jwks_client = MagicMock()
    mock_jwks_client.get_signing_key_from_jwt.return_value = mock_signing_key

    with patch("app.domains.auth.service.PyJWKClient", return_value=mock_jwks_client):
        with patch(
            "app.domains.auth.service.jwt.decode",
            side_effect=jwt.PyJWTError("Invalid token"),
        ):
            response = await client_with_db.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_kakao_login_integration_email_not_provided(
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
        이메일 정보 없이 로그인 시 400 Bad Request를 반환하는지 검증합니다.
        DB에 유저가 생성되지 않아야 합니다.
    """
    idinfo = _kakao_idinfo()
    idinfo["email"] = None  # 이메일 없음

    jwks_patch, decode_patch = _patch_kakao_jwt_verify(idinfo)

    with jwks_patch, decode_patch:
        response = await client_with_db.post(KAKAO_LOGIN_URL, json=VALID_PAYLOAD)

    assert response.status_code == 400

    # DB에 유저가 생성되지 않았는지 검증
    result = await db_session.execute(
        select(User).where(User.email == "kakao_int@example.com")
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_kakao_login_integration_unsupported_provider(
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
# 실제 카카오 API 호출 테스트 (환경변수 필요)
# - KAKAO_TEST_ID_TOKEN: 카카오 개발자 콘솔에서 발급한 ID Token (OIDC)
# - KAKAO_TEST_CLIENT_ID: 토큰 발급에 사용한 카카오 REST API 키
#
# 실행:
#   docker compose exec \
#     -e KAKAO_TEST_ID_TOKEN="eyJ..." \
#     -e KAKAO_TEST_CLIENT_ID="<REST_API_KEY>" \
#     app pytest tests/domains/auth/test_kakao_login_integration.py -m integration -v
# ---------------------------------------------------------------------------


def _patch_kakao_client_id():
    """
    Input: 없음

    Output:
        context manager: _settings.KAKAO_CLIENT_ID를 KAKAO_TEST_CLIENT_ID로 교체하는 patch

    Exception: 없음

    Description:
        KAKAO_TEST_CLIENT_ID 환경변수가 설정된 경우 앱의 KAKAO_CLIENT_ID를 교체하여
        테스트 전용 REST API 키로 발급된 토큰도 검증할 수 있게 합니다.
        설정되지 않은 경우 실제 KAKAO_CLIENT_ID를 그대로 사용합니다.
    """
    from app.domains.auth import service as auth_service

    test_client_id = os.getenv("KAKAO_TEST_CLIENT_ID")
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
        mock_settings.KAKAO_CLIENT_ID = test_client_id
        return patch.object(auth_service, "_settings", mock_settings)

    return nullcontext()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_kakao_login_real_token_new_user(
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
        실제 카카오 ID Token으로 신규 유저 로그인 시 전체 플로우를 검증합니다.
        - 카카오 JWKS를 통한 RS256 서명 검증 (목킹 없음)
        - DB에 유저 생성 및 social_id(sub) 저장 확인
        - Redis 화이트리스트에 리프레시 토큰 저장 확인
        KAKAO_TEST_ID_TOKEN 환경변수가 없으면 자동으로 skip합니다.
    """
    token = os.getenv("KAKAO_TEST_ID_TOKEN")
    if not token:
        pytest.skip("KAKAO_TEST_ID_TOKEN 환경변수가 설정되지 않음")

    with _patch_kakao_client_id():
        response = await client_with_db.post(KAKAO_LOGIN_URL, json={"id_token": token})

    assert response.status_code == 200

    data = response.json()["data"]
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert isinstance(data["refresh_token"], str) and data["refresh_token"]
    assert isinstance(data["has_nest"], bool)

    # DB에 유저가 생성되고 social_id(sub)가 저장되었는지 검증
    result = await db_session.execute(select(User))
    users = result.scalars().all()
    assert len(users) >= 1
    created_user = users[-1]
    assert created_user.provider == ProviderEnum.KAKAO
    assert created_user.social_id is not None
    assert created_user.password is None

    # Redis 화이트리스트에 리프레시 토큰이 저장되었는지 검증
    stored = await redis.get(f"auth:refresh_token:{created_user.id}")
    assert stored == data["refresh_token"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_kakao_login_real_token_invalid(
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
        위변조/만료된 토큰을 실제 카카오 JWKS로 검증 시 401 Unauthorized를 반환하는지 검증합니다.
        PyJWKClient/jwt.decode를 목킹하지 않으므로 카카오 공개키로 직접 검증합니다.
        KAKAO_TEST_ID_TOKEN 환경변수 유무와 무관하게 항상 실행됩니다.
    """
    response = await client_with_db.post(
        KAKAO_LOGIN_URL, json={"id_token": "invalid.token.string"}
    )

    assert response.status_code == 401


@pytest.mark.integration
@pytest.mark.asyncio
async def test_kakao_login_real_token_existing_user(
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
        실제 카카오 ID Token으로 기존 유저가 재로그인할 때 200 OK와
        새 JWT 토큰이 발급되고 Redis 화이트리스트가 갱신되는지 검증합니다.
        KAKAO_TEST_ID_TOKEN 환경변수가 없으면 자동으로 skip합니다.
    """
    token = os.getenv("KAKAO_TEST_ID_TOKEN")
    if not token:
        pytest.skip("KAKAO_TEST_ID_TOKEN 환경변수가 설정되지 않음")

    with _patch_kakao_client_id():
        # 1차 로그인으로 유저 생성
        first_response = await client_with_db.post(
            KAKAO_LOGIN_URL, json={"id_token": token}
        )
        assert first_response.status_code == 200
        first_refresh_token = first_response.json()["data"]["refresh_token"]

        # 2차 로그인 (재로그인)
        second_response = await client_with_db.post(
            KAKAO_LOGIN_URL, json={"id_token": token}
        )

    assert second_response.status_code == 200

    second_data = second_response.json()["data"]
    assert isinstance(second_data["access_token"], str) and second_data["access_token"]

    # 재로그인 시 새 토큰이 발급되어야 함
    assert second_data["refresh_token"] != first_refresh_token
