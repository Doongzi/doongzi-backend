from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, get_password_hash
from app.models.enums import ProviderEnum
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(
    db_session: AsyncSession,
    email: str = "withdrawal_int@example.com",
    nickname: str = "탈퇴통합유저",
    provider: ProviderEnum = ProviderEnum.LOCAL,
    social_id: str | None = None,
) -> User:
    """
    통합 테스트용 유저를 실제 DB에 삽입하고 반환합니다.

    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 유저 이메일
        nickname (str): 유저 닉네임
        provider (ProviderEnum): 가입 경로
        social_id (str | None): 소셜 로그인 고유 식별자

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
        provider=provider,
        social_id=social_id,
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

    Description:
        탈퇴 API 호출 시 인증 헤더로 사용합니다.
    """
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


def _patch_revoke(method: str = "post"):
    """
    소셜 Revoke API httpx 호출을 모킹하는 컨텍스트 매니저를 반환합니다.

    Input:
        method (str): HTTP 메서드 ("post" | "get")

    Output:
        patch: httpx.AsyncClient를 모킹하는 컨텍스트 매니저

    Exception:
        없음

    Description:
        통합 테스트에서 실제 외부 Revoke API 호출을 방지합니다.
    """
    mock_response = MagicMock()
    mock_response.status_code = 200

    mock_client = AsyncMock()
    setattr(mock_client, method, AsyncMock(return_value=mock_response))
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    return patch("app.domains.user.service.httpx.AsyncClient", return_value=mock_client)


# ---------------------------------------------------------------------------
# 탈퇴 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_withdrawal_integration_local(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
    redis: Redis,
) -> None:
    """
    LOCAL 유저 탈퇴 시 DB 마스킹, Redis 삭제가 실제로 반영되는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        redis (Redis): 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 또는 DB/Redis 상태가 예상과 다를 경우 발생

    Description:
        탈퇴 후 DB에서 email=None, nickname 마스킹, deleted_at 설정을 실제 조회로 확인합니다.
        Redis에서 refresh_token이 삭제됐는지도 확인합니다.
    """
    user = await _create_user(db_session)

    # Redis에 refresh_token 사전 등록
    refresh_key = f"auth:refresh_token:{user.id}"
    await redis.set(refresh_key, "dummy-refresh-token", ex=604800)

    response = await client_with_db.delete(
        "/api/v1/users/me",
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    assert response.json()["data"]["is_deleted"] is True

    # DB 상태 검증
    await db_session.refresh(user)
    assert user.deleted_at is not None
    assert user.email is None
    assert user.nickname == f"탈퇴한유저#{str(user.id)[:8]}"

    # Redis refresh_token 삭제 검증
    stored = await redis.get(refresh_key)
    assert stored is None


@pytest.mark.asyncio
async def test_withdrawal_integration_kakao(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
    redis: Redis,
) -> None:
    """
    KAKAO 유저 탈퇴 시 DB 마스킹, Redis 삭제가 정상 처리되는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        redis (Redis): 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 또는 DB/Redis 상태가 예상과 다를 경우 발생

    Description:
        카카오 Revoke API는 httpx mock으로 대체하여 외부 네트워크 호출을 차단합니다.
        Revoke 호출 여부는 검증하지 않으며, 탈퇴 후 DB(email, nickname, deleted_at)와
        Redis(refresh_token 삭제) 상태가 올바른지 확인합니다.
    """
    user = await _create_user(
        db_session,
        email="kakao_withdrawal@example.com",
        nickname="카카오탈퇴유저",
        provider=ProviderEnum.KAKAO,
        social_id="kakao-social-id-999",
    )

    refresh_key = f"auth:refresh_token:{user.id}"
    await redis.set(refresh_key, "dummy-refresh-token", ex=604800)

    with _patch_revoke(method="post"):
        response = await client_with_db.request(
            "DELETE",
            "/api/v1/users/me",
            headers=_auth_headers(user.id),
            json={"social_access_token": "kakao-access-token-test"},
        )

    assert response.status_code == 200

    await db_session.refresh(user)
    assert user.deleted_at is not None
    assert user.email is None
    assert user.nickname == f"탈퇴한유저#{str(user.id)[:8]}"

    stored = await redis.get(refresh_key)
    assert stored is None


@pytest.mark.asyncio
async def test_withdrawal_integration_naver(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
    redis: Redis,
) -> None:
    """
    NAVER 유저 탈퇴 시 DB 마스킹, Redis 삭제가 정상 처리되는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        redis (Redis): 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 또는 DB/Redis 상태가 예상과 다를 경우 발생

    Description:
        네이버 Revoke API는 httpx mock으로 대체하여 외부 네트워크 호출을 차단합니다.
        Revoke 호출 여부는 검증하지 않으며, 탈퇴 후 DB(email, deleted_at)와
        Redis(refresh_token 삭제) 상태가 올바른지 확인합니다.
    """
    user = await _create_user(
        db_session,
        email="naver_withdrawal@example.com",
        nickname="네이버탈퇴유저",
        provider=ProviderEnum.NAVER,
        social_id="naver-social-id-888",
    )

    refresh_key = f"auth:refresh_token:{user.id}"
    await redis.set(refresh_key, "dummy-refresh-token", ex=604800)

    with _patch_revoke(method="get"):
        response = await client_with_db.request(
            "DELETE",
            "/api/v1/users/me",
            headers=_auth_headers(user.id),
            json={"social_access_token": "naver-access-token-test"},
        )

    assert response.status_code == 200

    await db_session.refresh(user)
    assert user.deleted_at is not None
    assert user.email is None

    stored = await redis.get(refresh_key)
    assert stored is None


@pytest.mark.asyncio
async def test_withdrawal_integration_google(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    GOOGLE 유저 탈퇴 시 백엔드 httpx 호출 없이 200 OK를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우, 또는 httpx.AsyncClient가 호출된 경우 발생

    Description:
        GOOGLE Revoke는 프론트엔드 책임이므로 백엔드에서 httpx.AsyncClient가
        인스턴스화되지 않아야 합니다. mock_http.assert_not_called()로 이를 검증합니다.
    """
    user = await _create_user(
        db_session,
        email="google_withdrawal@example.com",
        nickname="구글탈퇴유저",
        provider=ProviderEnum.GOOGLE,
        social_id="google-social-id-777",
    )

    with patch("app.domains.user.service.httpx.AsyncClient") as mock_http:
        response = await client_with_db.delete(
            "/api/v1/users/me",
            headers=_auth_headers(user.id),
        )
        mock_http.assert_not_called()

    assert response.status_code == 200


# ---------------------------------------------------------------------------
# 탈퇴 실패 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_withdrawal_integration_no_token(
    client_with_db: AsyncClient,
) -> None:
    """
    Authorization 헤더 없이 탈퇴 요청 시 401 Unauthorized를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생

    Description:
        인증 토큰 없이 접근 시 MissingTokenException(401)이 발생해야 합니다.
    """
    response = await client_with_db.delete("/api/v1/users/me")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_withdrawal_integration_already_withdrawn(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    이미 탈퇴한 계정으로 탈퇴 재요청 시 400 Bad Request를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        첫 번째 탈퇴로 deleted_at이 설정된 후, 동일 토큰으로 재요청하면
        AlreadyWithdrawnException(400)이 발생해야 합니다.
    """
    user = await _create_user(
        db_session,
        email="already_withdrawn@example.com",
        nickname="중복탈퇴유저",
    )
    access_token = create_access_token({"sub": str(user.id)})
    headers = {"Authorization": f"Bearer {access_token}"}

    # 첫 번째 탈퇴 (성공)
    response_first = await client_with_db.delete("/api/v1/users/me", headers=headers)
    assert response_first.status_code == 200

    # 두 번째 탈퇴 (실패)
    response_second = await client_with_db.delete("/api/v1/users/me", headers=headers)
    assert response_second.status_code == 400


# ---------------------------------------------------------------------------
# 탈퇴 후 로그인 차단 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_blocked_after_local_withdrawal(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    탈퇴 완료 후 동일 이메일로 로컬 로그인 시도 시 401 Unauthorized를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        None

    Exception:
        AssertionError: 탈퇴 후 로그인 응답이 401이 아닐 경우 발생

    Description:
        탈퇴 시 email=None으로 마스킹되므로, 동일 이메일로 로그인을 시도해도
        DB 조회 자체가 실패하여 InvalidCredentialsException(401)이 반환됩니다.
        deleted_at 체크는 이메일 조회 성공을 전제로 하므로 이 경로에서는 도달하지 않습니다.
    """
    email = "block_after_withdrawal@example.com"
    user = await _create_user(db_session, email=email, nickname="로그인차단유저")
    headers = _auth_headers(user.id)

    # 탈퇴 처리 (email → None 마스킹)
    await client_with_db.delete("/api/v1/users/me", headers=headers)

    # 탈퇴 후 로그인 시도 — email=None으로 조회 실패 → InvalidCredentialsException(401)
    login_response = await client_with_db.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Password123!"},
    )
    assert login_response.status_code == 401


@pytest.mark.asyncio
async def test_redis_token_cleared_after_withdrawal(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
    redis: Redis,
) -> None:
    """
    탈퇴 완료 후 Redis의 refresh_token이 삭제되어 토큰 재발급이 불가한지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        redis (Redis): 테스트 격리용 Redis 클라이언트

    Output:
        None

    Exception:
        AssertionError: 토큰 재발급 응답이 401이 아닐 경우 발생

    Description:
        탈퇴 후 Redis에서 refresh_token이 삭제되어 토큰 재발급 요청이 401을 반환해야 합니다.
    """
    from app.core.security import create_refresh_token

    user = await _create_user(
        db_session,
        email="redis_clear@example.com",
        nickname="레디스삭제확인유저",
    )

    # refresh_token을 Redis에 사전 등록
    refresh_token = create_refresh_token({"sub": str(user.id)})
    await redis.set(f"auth:refresh_token:{user.id}", refresh_token, ex=604800)

    # 탈퇴 처리
    await client_with_db.delete("/api/v1/users/me", headers=_auth_headers(user.id))

    # Redis에서 삭제됐는지 직접 확인
    stored = await redis.get(f"auth:refresh_token:{user.id}")
    assert stored is None

    # 삭제된 토큰으로 재발급 시도 → 401
    reissue_response = await client_with_db.post(
        "/api/v1/auth/token/refresh",
        json={"refresh_token": refresh_token},
    )
    assert reissue_response.status_code == 401
