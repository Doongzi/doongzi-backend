import uuid
from unittest.mock import MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, get_password_hash
from app.models.enums import ProviderEnum
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


async def _create_user(
    db_session: AsyncSession,
    email: str = "profile_int@example.com",
    nickname: str = "통합테스트유저",
    password: str = "CurrentPass1!",
    provider: ProviderEnum = ProviderEnum.LOCAL,
    social_id: str | None = None,
) -> User:
    """
    통합 테스트용 유저를 실제 DB에 삽입하고 반환합니다.

    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        email (str): 유저 이메일
        nickname (str): 유저 닉네임
        password (str): 평문 비밀번호 (LOCAL 유저)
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
        password=get_password_hash(password)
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
    Input:
        user_id: 유저의 UUID
    Output:
        dict: Authorization Bearer 헤더
    Exception:
        없음
    Description:
        API 호출 시 인증 헤더로 사용합니다.
    """
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


def _mock_s3_settings() -> MagicMock:
    mock_settings = MagicMock()
    mock_settings.S3_BUCKET_NAME = "test-bucket"
    mock_settings.AWS_REGION = "ap-northeast-2"
    return mock_settings


def _profile_s3_key(user_id: uuid.UUID, filename: str = "abc.jpeg") -> str:
    return f"profile/{user_id}/{filename}"


def _profile_url(s3_key: str) -> str:
    return f"https://test-bucket.s3.ap-northeast-2.amazonaws.com/{s3_key}"


# ---------------------------------------------------------------------------
# 닉네임 변경
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_nickname_integration_success(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    닉네임 변경 시 DB에 실제로 반영되는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output:
        None
    Exception:
        AssertionError: 응답 코드나 DB 상태가 예상과 다를 경우 발생
    Description:
        변경 후 DB를 refresh하여 nickname이 실제로 업데이트되었는지 확인합니다.
    """
    user = await _create_user(db_session)

    response = await client_with_db.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "변경된닉네임"},
    )

    assert response.status_code == 200
    await db_session.refresh(user)
    assert user.nickname == "변경된닉네임"


@pytest.mark.asyncio
async def test_update_nickname_integration_duplicate(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    이미 사용 중인 닉네임으로 변경 시 409를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 409가 아닐 경우 발생
    Description:
        두 유저 생성 후 한 유저가 다른 유저의 닉네임으로 변경 시도합니다.
    """
    user_a = await _create_user(db_session, email="a@example.com", nickname="닉네임A")
    user_b = await _create_user(db_session, email="b@example.com", nickname="닉네임B")

    response = await client_with_db.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user_a.id),
        json={"nickname": user_b.nickname},
    )

    assert response.status_code == 409


@pytest.mark.asyncio
async def test_update_nickname_integration_same_nickname(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    현재와 동일한 닉네임으로 변경 시 200 OK를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아닐 경우 발생
    Description:
        본인 닉네임은 중복 검사에서 제외되므로 동일 닉네임 변경은 허용됩니다.
    """
    user = await _create_user(db_session, nickname="내닉네임")

    response = await client_with_db.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "내닉네임"},
    )

    assert response.status_code == 200


# ---------------------------------------------------------------------------
# 비밀번호 변경
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_password_integration_success(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    비밀번호 변경 시 DB의 password 해시가 실제로 변경되는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아니거나 password 해시가 변경되지 않은 경우 발생
    Description:
        변경 전후 password 해시를 비교하여 실제로 바뀌었는지 확인합니다.
    """
    user = await _create_user(
        db_session, email="pw_change@example.com", nickname="비번변경유저"
    )
    old_password_hash = user.password

    response = await client_with_db.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "CurrentPass1!", "new_password": "NewPassword1!"},
    )

    assert response.status_code == 200
    await db_session.refresh(user)
    assert user.password != old_password_hash


@pytest.mark.asyncio
async def test_update_password_integration_wrong_current(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    현재 비밀번호 불일치 시 401을 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 401이 아닐 경우 발생
    Description:
        잘못된 현재 비밀번호로 요청 시 InvalidCurrentPasswordException(401)이 발생해야 합니다.
    """
    user = await _create_user(
        db_session, email="pw_wrong@example.com", nickname="비번틀림유저"
    )

    response = await client_with_db.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "WrongPass1!", "new_password": "NewPassword1!"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_update_password_integration_social_user(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    소셜 로그인 유저가 비밀번호 변경 시 400을 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생
    Description:
        password 필드가 None인 소셜 유저는 SocialUserPasswordChangeException(400)을 반환해야 합니다.
    """
    user = await _create_user(
        db_session,
        email="social_pw@example.com",
        nickname="소셜비번유저",
        provider=ProviderEnum.KAKAO,
        social_id="kakao-123",
    )

    response = await client_with_db.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "CurrentPass1!", "new_password": "NewPassword1!"},
    )

    assert response.status_code == 400


# ---------------------------------------------------------------------------
# 프로필 사진 presigned URL 발급
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_profile_image_presigned_url_integration_success(
    client_with_db: AsyncClient,
) -> None:
    """
    유효한 content_type으로 요청 시 200 OK와 upload_url, profile_url을 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아니거나 응답 필드가 누락된 경우 발생
    Description:
        S3 presigned URL 생성은 mock으로 대체하여 외부 의존성을 제거합니다.
    """
    user_id = uuid.uuid4()
    mock_settings = MagicMock()
    mock_settings.S3_BUCKET_NAME = "test-bucket"
    mock_settings.AWS_REGION = "ap-northeast-2"

    with (
        patch(
            "app.domains.user.service.generate_presigned_upload_url",
            return_value="https://s3.presigned.url/upload",
        ),
        patch("app.domains.user.service.get_settings", return_value=mock_settings),
    ):
        response = await client_with_db.post(
            "/api/v1/users/me/profile-image/presigned-url",
            headers=_auth_headers(user_id),
            json={"content_type": "image/webp"},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["upload_url"] == "https://s3.presigned.url/upload"
    assert "profile/" in data["profile_url"]
    assert data["profile_url"].endswith(".webp")


@pytest.mark.asyncio
async def test_get_profile_image_presigned_url_integration_invalid_type(
    client_with_db: AsyncClient,
) -> None:
    """
    허용되지 않는 MIME 타입 요청 시 422를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 422가 아닐 경우 발생
    Description:
        image/gif는 허용되지 않으므로 Pydantic 검증 단계에서 422가 반환되어야 합니다.
    """
    response = await client_with_db.post(
        "/api/v1/users/me/profile-image/presigned-url",
        headers=_auth_headers(uuid.uuid4()),
        json={"content_type": "image/gif"},
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# 프로필 사진 DB 저장
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_profile_image_integration_success(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    profile_url 저장 시 DB에 실제로 반영되는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아니거나 profile_url이 DB에 저장되지 않은 경우 발생
    Description:
        변경 후 DB를 refresh하여 profile_url이 실제로 업데이트되었는지 확인합니다.
    """
    user = await _create_user(
        db_session, email="img_update@example.com", nickname="이미지변경유저"
    )
    s3_key = _profile_s3_key(user.id)
    new_url = _profile_url(s3_key)

    with (
        patch(
            "app.domains.user.service.get_settings", return_value=_mock_s3_settings()
        ),
        patch(
            "app.domains.user.service.head_object",
            return_value={"ContentLength": 1024, "ContentType": "image/jpeg"},
        ),
        patch(
            "app.domains.user.service.get_object_range",
            return_value=b"\xff\xd8\xff\xe0",
        ),
    ):
        response = await client_with_db.patch(
            "/api/v1/users/me/profile-image",
            headers=_auth_headers(user.id),
            json={"profile_url": new_url, "s3_key": s3_key},
        )

    assert response.status_code == 200
    await db_session.refresh(user)
    assert user.profile_url == new_url


@pytest.mark.asyncio
async def test_update_profile_image_integration_user_not_found(
    client_with_db: AsyncClient,
) -> None:
    """
    존재하지 않는 유저의 토큰으로 요청 시 404를 반환하는지 검증합니다.

    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생
    Description:
        DB에 존재하지 않는 UUID로 요청 시 UserNotFoundException(404)가 발생해야 합니다.
    """
    response = await client_with_db.patch(
        "/api/v1/users/me/profile-image",
        headers=_auth_headers(uuid.uuid4()),
        json={
            "profile_url": "https://example.com/image.jpg",
            "s3_key": "profile/test.jpg",
        },
    )

    assert response.status_code == 404
