import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.core.security import create_access_token, get_password_hash
from app.db.session import get_db
from app.main import app
from app.models.enums import ProviderEnum


# ---------------------------------------------------------------------------
# 픽스처
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """
    Input: 없음
    Output: AsyncClient
    Exception: 없음
    Description: 단위 테스트용 HTTP 클라이언트. 각 테스트에서 의존성을 직접 모킹합니다.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


class _FakeUser:
    """프로필 수정 검증용 최소 유저 객체."""

    def __init__(
        self,
        provider: ProviderEnum = ProviderEnum.LOCAL,
        deleted_at: datetime | None = None,
    ) -> None:
        self.id = uuid.uuid4()
        self.email = "user@example.com"
        self.nickname = "테스트유저"
        self.profile_url = None
        self.password = (
            get_password_hash("CurrentPass1!")
            if provider == ProviderEnum.LOCAL
            else None
        )
        self.provider = provider
        self.deleted_at = deleted_at


def _db_override(user, scalar_return=None):
    """
    db.get / db.scalar 호출을 모킹하는 DB 의존성 팩토리.

    Input:
        user: db.get 호출 시 반환할 유저 객체
        scalar_return: db.scalar 호출 시 반환할 값 (닉네임 중복 확인용)

    Output:
        tuple[callable, AsyncMock]: (의존성 오버라이드 함수, mock 객체)

    Exception: 없음
    """
    mock_db = AsyncMock()
    mock_db.get.return_value = user
    mock_db.scalar.return_value = scalar_return

    async def _override():
        yield mock_db

    return _override, mock_db


def _auth_headers(user_id) -> dict:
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
# 닉네임 변경 — 성공
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_nickname_success(client: AsyncClient) -> None:
    """
    정상 요청 시 200 OK를 반환하고 DB에 닉네임이 저장되는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아니거나 DB commit이 호출되지 않은 경우
    Description:
        중복 없는 닉네임으로 요청 시 user.nickname 변경 후 commit이 호출되어야 합니다.
    """
    user = _FakeUser()
    db_override, mock_db = _db_override(user, scalar_return=None)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "새닉네임"},
    )

    assert response.status_code == status.HTTP_200_OK
    assert user.nickname == "새닉네임"
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------
# 닉네임 변경 — 실패
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_nickname_no_token(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 토큰 없이 요청 시 401을 반환해야 합니다.
    """
    response = await client.patch(
        "/api/v1/users/me/nickname", json={"nickname": "새닉네임"}
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_update_nickname_user_not_found(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 존재하지 않는 유저의 토큰으로 요청 시 404를 반환해야 합니다.
    """
    db_override, _ = _db_override(user=None)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(uuid.uuid4()),
        json={"nickname": "새닉네임"},
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_update_nickname_withdrawn_user(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 탈퇴한 유저의 토큰으로 요청 시 400을 반환해야 합니다.
    """
    user = _FakeUser(deleted_at=datetime.now(timezone.utc))
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "새닉네임"},
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_update_nickname_duplicate(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 이미 사용 중인 닉네임으로 요청 시 409를 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user, scalar_return=uuid.uuid4())
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "중복닉네임"},
    )
    assert response.status_code == status.HTTP_409_CONFLICT


@pytest.mark.asyncio
async def test_update_nickname_too_short(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 2자 미만 닉네임 요청 시 422를 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "가"},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.asyncio
async def test_update_nickname_too_long(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 20자 초과 닉네임 요청 시 422를 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "가" * 21},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.asyncio
async def test_update_nickname_whitespace_only(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 공백만으로 구성된 닉네임 요청 시 422를 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/nickname",
        headers=_auth_headers(user.id),
        json={"nickname": "   "},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# ---------------------------------------------------------------------------
# 비밀번호 변경 — 성공
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_password_success(client: AsyncClient) -> None:
    """
    올바른 현재 비밀번호와 유효한 새 비밀번호로 요청 시 200 OK를 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아니거나 DB commit이 호출되지 않은 경우
    Description:
        현재 비밀번호 검증 후 새 비밀번호가 해싱되어 저장되어야 합니다.
    """
    user = _FakeUser()
    db_override, mock_db = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "CurrentPass1!", "new_password": "NewPassword1!"},
    )

    assert response.status_code == status.HTTP_200_OK
    mock_db.commit.assert_called_once()


# ---------------------------------------------------------------------------
# 비밀번호 변경 — 실패
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_password_no_token(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 토큰 없이 요청 시 401을 반환해야 합니다.
    """
    response = await client.patch(
        "/api/v1/users/me/password",
        json={"current_password": "CurrentPass1!", "new_password": "NewPassword1!"},
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_update_password_user_not_found(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 존재하지 않는 유저의 토큰으로 요청 시 404를 반환해야 합니다.
    """
    db_override, _ = _db_override(user=None)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(uuid.uuid4()),
        json={"current_password": "CurrentPass1!", "new_password": "NewPassword1!"},
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_update_password_withdrawn_user(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 탈퇴한 유저의 토큰으로 요청 시 400을 반환해야 합니다.
    """
    user = _FakeUser(deleted_at=datetime.now(timezone.utc))
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "CurrentPass1!", "new_password": "NewPassword1!"},
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_update_password_social_user(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 소셜 로그인 유저가 비밀번호 변경 시 400을 반환해야 합니다.
    """
    user = _FakeUser(provider=ProviderEnum.KAKAO)
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "CurrentPass1!", "new_password": "NewPassword1!"},
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_update_password_wrong_current_password(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 현재 비밀번호 불일치 시 401을 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "WrongPass1!", "new_password": "NewPassword1!"},
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_update_password_invalid_new_password(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 새 비밀번호가 규칙을 위반할 경우 422를 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "CurrentPass1!", "new_password": "tooshort"},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.asyncio
async def test_update_password_missing_special_char(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 특수문자 없는 새 비밀번호 요청 시 422를 반환해야 합니다.
    """
    user = _FakeUser()
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/password",
        headers=_auth_headers(user.id),
        json={"current_password": "CurrentPass1!", "new_password": "NoSpecialChar1"},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# ---------------------------------------------------------------------------
# 프로필 사진 presigned URL 발급 — 성공
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_profile_image_presigned_url_success(client: AsyncClient) -> None:
    """
    유효한 content_type으로 요청 시 200 OK와 upload_url, profile_url을 반환하는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아니거나 응답 필드가 누락된 경우
    Description:
        S3 presigned URL 생성을 mock하여 응답 구조와 필드를 검증합니다.
    """
    user = _FakeUser()

    mock_settings = MagicMock()
    mock_settings.S3_BUCKET_NAME = "test-bucket"
    mock_settings.AWS_REGION = "ap-northeast-2"

    with (
        patch(
            "app.domains.user.service.generate_presigned_upload_url",
            return_value="https://s3.presigned.url/upload",
        ) as mock_s3,
        patch("app.domains.user.service.get_settings", return_value=mock_settings),
    ):
        response = await client.post(
            "/api/v1/users/me/profile-image/presigned-url",
            headers=_auth_headers(user.id),
            json={"content_type": "image/jpeg"},
        )

    assert response.status_code == status.HTTP_200_OK
    data = response.json()["data"]
    assert data["upload_url"] == "https://s3.presigned.url/upload"
    assert "profile_url" in data
    assert "profile/" in data["profile_url"]
    mock_s3.assert_called_once()


@pytest.mark.asyncio
async def test_get_profile_image_presigned_url_png(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: image/png content_type으로 요청 시 200 OK를 반환해야 합니다.
    """
    user = _FakeUser()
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
        response = await client.post(
            "/api/v1/users/me/profile-image/presigned-url",
            headers=_auth_headers(user.id),
            json={"content_type": "image/png"},
        )

    assert response.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# 프로필 사진 presigned URL 발급 — 실패
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_profile_image_presigned_url_no_token(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 토큰 없이 요청 시 401을 반환해야 합니다.
    """
    response = await client.post(
        "/api/v1/users/me/profile-image/presigned-url",
        json={"content_type": "image/jpeg"},
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_get_profile_image_presigned_url_invalid_content_type(
    client: AsyncClient,
) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 허용되지 않는 MIME 타입 요청 시 422를 반환해야 합니다.
    """
    user = _FakeUser()

    response = await client.post(
        "/api/v1/users/me/profile-image/presigned-url",
        headers=_auth_headers(user.id),
        json={"content_type": "image/gif"},
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# ---------------------------------------------------------------------------
# 프로필 사진 DB 저장 — 성공
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_profile_image_success(client: AsyncClient) -> None:
    """
    유효한 profile_url로 요청 시 200 OK를 반환하고 DB에 저장되는지 검증합니다.

    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output:
        None
    Exception:
        AssertionError: 응답 코드가 200이 아니거나 profile_url이 저장되지 않은 경우
    Description:
        S3 업로드 완료 후 profile_url을 전달하면 DB에 저장되어야 합니다.
    """
    user = _FakeUser()
    db_override, mock_db = _db_override(user)
    app.dependency_overrides[get_db] = db_override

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
        response = await client.patch(
            "/api/v1/users/me/profile-image",
            headers=_auth_headers(user.id),
            json={"profile_url": new_url, "s3_key": s3_key},
        )

    assert response.status_code == status.HTTP_200_OK
    assert user.profile_url == new_url
    mock_db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_update_profile_image_rejects_path_mismatch(
    client: AsyncClient,
) -> None:
    user = _FakeUser()
    db_override, mock_db = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    other_user_id = uuid.uuid4()
    s3_key = _profile_s3_key(other_user_id)
    response = await client.patch(
        "/api/v1/users/me/profile-image",
        headers=_auth_headers(user.id),
        json={"profile_url": _profile_url(s3_key), "s3_key": s3_key},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    mock_db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_update_profile_image_rejects_wrong_content_type_and_deletes_upload(
    client: AsyncClient,
) -> None:
    user = _FakeUser()
    db_override, mock_db = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    s3_key = _profile_s3_key(user.id)

    with (
        patch(
            "app.domains.user.service.get_settings", return_value=_mock_s3_settings()
        ),
        patch(
            "app.domains.user.service.head_object",
            return_value={"ContentLength": 1024, "ContentType": "text/html"},
        ),
        patch("app.domains.user.service.delete_object") as mock_delete,
    ):
        response = await client.patch(
            "/api/v1/users/me/profile-image",
            headers=_auth_headers(user.id),
            json={"profile_url": _profile_url(s3_key), "s3_key": s3_key},
        )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    mock_delete.assert_called_once_with(s3_key)
    mock_db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_update_profile_image_rejects_invalid_magic_bytes_and_deletes_upload(
    client: AsyncClient,
) -> None:
    user = _FakeUser()
    db_override, mock_db = _db_override(user)
    app.dependency_overrides[get_db] = db_override
    s3_key = _profile_s3_key(user.id, "abc.png")

    with (
        patch(
            "app.domains.user.service.get_settings", return_value=_mock_s3_settings()
        ),
        patch(
            "app.domains.user.service.head_object",
            return_value={"ContentLength": 1024, "ContentType": "image/png"},
        ),
        patch("app.domains.user.service.get_object_range", return_value=b"not-png"),
        patch("app.domains.user.service.delete_object") as mock_delete,
    ):
        response = await client.patch(
            "/api/v1/users/me/profile-image",
            headers=_auth_headers(user.id),
            json={"profile_url": _profile_url(s3_key), "s3_key": s3_key},
        )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    mock_delete.assert_called_once_with(s3_key)
    mock_db.commit.assert_not_called()


# ---------------------------------------------------------------------------
# 프로필 사진 DB 저장 — 실패
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_profile_image_no_token(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 토큰 없이 요청 시 401을 반환해야 합니다.
    """
    response = await client.patch(
        "/api/v1/users/me/profile-image",
        json={
            "profile_url": "https://example.com/image.jpg",
            "s3_key": "profile/test.jpg",
        },
    )
    assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_update_profile_image_user_not_found(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 존재하지 않는 유저의 토큰으로 요청 시 404를 반환해야 합니다.
    """
    db_override, _ = _db_override(user=None)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/profile-image",
        headers=_auth_headers(uuid.uuid4()),
        json={
            "profile_url": "https://example.com/image.jpg",
            "s3_key": "profile/test.jpg",
        },
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_update_profile_image_withdrawn_user(client: AsyncClient) -> None:
    """
    Input: client
    Output: None
    Exception: AssertionError
    Description: 탈퇴한 유저의 토큰으로 요청 시 400을 반환해야 합니다.
    """
    user = _FakeUser(deleted_at=datetime.now(timezone.utc))
    db_override, _ = _db_override(user)
    app.dependency_overrides[get_db] = db_override

    response = await client.patch(
        "/api/v1/users/me/profile-image",
        headers=_auth_headers(user.id),
        json={
            "profile_url": "https://example.com/image.jpg",
            "s3_key": "profile/test.jpg",
        },
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST
