import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, get_password_hash
from app.models.enums import ProviderEnum
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(
    db_session: AsyncSession,
    email: str = "me_int@example.com",
    nickname: str = "통합테스트유저",
    profile_url: str | None = None,
    provider: ProviderEnum = ProviderEnum.LOCAL,
) -> User:
    """
    통합 테스트용 유저를 실제 DB에 삽입하고 반환합니다.

    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 유저 이메일
        nickname (str): 유저 닉네임
        profile_url (str | None): 프로필 이미지 URL
        provider (ProviderEnum): 가입 경로

    Output:
        User: 저장된 User ORM 객체

    Exception:
        없음

    Description:
        테스트 종료 후 db_session 픽스처에 의해 자동 롤백됩니다.
    """
    user = User(
        email=email,
        password=get_password_hash("Password123!")
        if provider == ProviderEnum.LOCAL
        else None,
        nickname=nickname,
        profile_url=profile_url,
        provider=provider,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


def _auth_headers(user_id) -> dict:
    """
    유저 UUID로 Authorization 헤더를 생성합니다.

    Input:
        user_id: 유저의 UUID

    Output:
        dict: Authorization Bearer 헤더

    Exception:
        없음
    """
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_my_profile_integration_success(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    실제 DB에 저장된 유저의 내정보 조회 시 200 OK와 올바른 프로필을 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드나 데이터가 예상과 다를 경우 발생

    Description:
        DB에 삽입한 유저의 id, email, nickname, profile_url, created_at이
        응답과 정확히 일치하는지 검증합니다.
    """
    user = await _create_user(db_session)

    response = await client_with_db.get(
        "/api/v1/users/me",
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200

    data = response.json()["data"]
    assert data["user_id"] == str(user.id)
    assert data["email"] == user.email
    assert data["nickname"] == user.nickname
    assert data["profile_url"] == user.profile_url
    assert "created_at" in data


@pytest.mark.asyncio
async def test_get_my_profile_integration_with_profile_url(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    profile_url이 있는 유저 조회 시 해당 URL이 응답에 포함되는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: profile_url이 응답에 없거나 다를 경우 발생

    Description:
        profile_url을 포함한 유저를 DB에 저장 후 응답에 그대로 반환되는지 확인합니다.
    """
    profile_url = "https://example.com/avatar.png"
    user = await _create_user(
        db_session,
        email="profile_url_int@example.com",
        nickname="프로필URL유저",
        profile_url=profile_url,
    )

    response = await client_with_db.get(
        "/api/v1/users/me",
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    assert response.json()["data"]["profile_url"] == profile_url


# ---------------------------------------------------------------------------
# 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_my_profile_integration_no_token(
    client_with_db: AsyncClient,
) -> None:
    """
    Authorization 헤더 없이 요청 시 401 Unauthorized를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        인증 토큰 없이 접근 시 MissingTokenException(401)이 발생해야 합니다.
    """
    response = await client_with_db.get("/api/v1/users/me")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_my_profile_integration_user_not_found(
    client_with_db: AsyncClient,
) -> None:
    """
    토큰은 유효하나 DB에 존재하지 않는 UUID로 요청 시 404를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생

    Description:
        존재하지 않는 user_id를 담은 토큰으로 요청 시 UserNotFoundException(404)가 발생해야 합니다.
    """
    non_existent_id = uuid.uuid4()
    response = await client_with_db.get(
        "/api/v1/users/me",
        headers=_auth_headers(non_existent_id),
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_my_profile_integration_withdrawn_user(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    탈퇴한 유저로 내정보 조회 시 400 Bad Request를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        탈퇴 처리(deleted_at 설정)된 유저의 토큰으로 조회 시
        AlreadyWithdrawnException(400)이 발생해야 합니다.
    """
    user = await _create_user(
        db_session,
        email="withdrawn_profile@example.com",
        nickname="탈퇴프로필유저",
    )

    # 탈퇴 처리
    user.deleted_at = datetime.now(timezone.utc)
    await db_session.commit()

    response = await client_with_db.get(
        "/api/v1/users/me",
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 400
