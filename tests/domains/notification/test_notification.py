import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.core.redis import get_cache_redis
from app.core.security import create_access_token
from app.db.session import get_db
from app.domains.notification import router as notification_router
from app.main import app
from app.models.enums import NotificationReferenceTypeEnum

# ---------------------------------------------------------------------------
# 픽스처
# ---------------------------------------------------------------------------

NOW = datetime(2026, 3, 30, 12, 0, 0, tzinfo=timezone.utc)
NOTIFICATION_URL = "/api/v1/notifications"


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """단위 테스트용 HTTP 클라이언트."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


def _auth_headers(user_id: uuid.UUID | None = None) -> tuple[dict, uuid.UUID]:
    """인증 헤더 + user_id 반환."""
    uid = user_id or uuid.uuid4()
    token = create_access_token({"sub": str(uid)})
    return {"Authorization": f"Bearer {token}"}, uid


class _FakeNotification:
    """Notification ORM 모킹용."""

    def __init__(
        self,
        user_id: uuid.UUID | None = None,
        notification_id: uuid.UUID | None = None,
        is_read: bool = False,
        deleted_at: datetime | None = None,
    ):
        self.id = notification_id or uuid.uuid4()
        self.user_id = user_id or uuid.uuid4()
        self.nest_id = uuid.uuid4()
        self.reference_type = NotificationReferenceTypeEnum.ISSUANCE
        self.reference_id = uuid.uuid4()
        self.title = "등기부등본 발급 완료"
        self.message = "등기부등본이 성공적으로 발급되었습니다."
        self.is_read = is_read
        self.created_at = NOW
        self.updated_at = None
        self.deleted_at = deleted_at


def _make_execute_result(scalar_one=None, scalars_all=None, scalar_one_result=None):
    """execute() 반환값 mock 생성."""
    result = MagicMock()
    result.scalar_one_or_none.return_value = scalar_one
    result.scalar_one.return_value = scalar_one_result
    if scalars_all is not None:
        scalars_mock = MagicMock()
        scalars_mock.all.return_value = scalars_all
        result.scalars.return_value = scalars_mock
    return result


def _mock_db_list(notifications: list, total: int, issuance_tasks: list | None = None):
    """get_notifications용 DB mock — COUNT, 알림 SELECT, 발급 작업 SELECT 순서."""
    mock_db = AsyncMock()
    call_count = 0

    async def _side_effect(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # COUNT 쿼리
            r = MagicMock()
            r.scalar_one.return_value = total
            return r
        # SELECT 쿼리
        r = MagicMock()
        scalars = MagicMock()
        scalars.all.return_value = (
            notifications if call_count == 2 else (issuance_tasks or [])
        )
        r.scalars.return_value = scalars
        return r

    mock_db.execute = AsyncMock(side_effect=_side_effect)

    async def _override():
        yield mock_db

    return _override, mock_db


def _mock_db_single(notification):
    """단건 조회용 DB mock."""
    mock_db = AsyncMock()
    mock_db.execute.return_value = _make_execute_result(scalar_one=notification)

    async def _override():
        yield mock_db

    return _override, mock_db


# ---------------------------------------------------------------------------
# GET /api/v1/notifications — 목록 조회
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_notifications_returns_200(client: AsyncClient):
    """알림 목록 조회 성공."""
    headers, uid = _auth_headers()
    notification = _FakeNotification(user_id=uid)

    override, _ = _mock_db_list(notifications=[notification], total=1)
    app.dependency_overrides[get_db] = override

    resp = await client.get(NOTIFICATION_URL + "/", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    assert body["data"]["total"] == 1
    assert body["data"]["page"] == 1
    assert body["data"]["size"] == 20
    assert len(body["data"]["notifications"]) == 1
    assert body["data"]["notifications"][0]["title"] == "등기부등본 발급 완료"


@pytest.mark.asyncio
async def test_list_notifications_empty(client: AsyncClient):
    """알림 없을 때 빈 배열 반환."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_list(notifications=[], total=0)
    app.dependency_overrides[get_db] = override

    resp = await client.get(NOTIFICATION_URL + "/", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    assert body["data"]["total"] == 0
    assert body["data"]["notifications"] == []


@pytest.mark.asyncio
async def test_list_notifications_pagination(client: AsyncClient):
    """page/size 파라미터 적용 확인."""
    headers, uid = _auth_headers()
    notifications = [_FakeNotification(user_id=uid) for _ in range(5)]

    override, _ = _mock_db_list(notifications=notifications, total=50)
    app.dependency_overrides[get_db] = override

    resp = await client.get(
        NOTIFICATION_URL + "/", headers=headers, params={"page": 2, "size": 5}
    )

    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    assert body["data"]["page"] == 2
    assert body["data"]["size"] == 5
    assert body["data"]["total"] == 50
    assert len(body["data"]["notifications"]) == 5


@pytest.mark.asyncio
async def test_list_notifications_no_auth(client: AsyncClient):
    """인증 없이 목록 조회 시 401."""
    resp = await client.get(NOTIFICATION_URL + "/")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_list_notifications_invalid_page(client: AsyncClient):
    """page=0이면 422."""
    headers, _ = _auth_headers()
    resp = await client.get(NOTIFICATION_URL + "/", headers=headers, params={"page": 0})
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# ---------------------------------------------------------------------------
# GET /api/v1/notifications/unread-count
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_unread_count_returns_200(client: AsyncClient):
    """읽지 않은 알림 수 조회 성공."""
    headers, _ = _auth_headers()

    mock_db = AsyncMock()
    result = MagicMock()
    result.scalar_one.return_value = 3
    mock_db.execute.return_value = result

    async def _override():
        yield mock_db

    app.dependency_overrides[get_db] = _override

    resp = await client.get(NOTIFICATION_URL + "/unread-count", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["data"]["count"] == 3


@pytest.mark.asyncio
async def test_get_unread_count_zero(client: AsyncClient):
    """읽지 않은 알림 없을 때 0 반환."""
    headers, _ = _auth_headers()

    mock_db = AsyncMock()
    result = MagicMock()
    result.scalar_one.return_value = 0
    mock_db.execute.return_value = result

    async def _override():
        yield mock_db

    app.dependency_overrides[get_db] = _override

    resp = await client.get(NOTIFICATION_URL + "/unread-count", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["data"]["count"] == 0


@pytest.mark.asyncio
async def test_get_unread_count_no_auth(client: AsyncClient):
    """인증 없이 조회 시 401."""
    resp = await client.get(NOTIFICATION_URL + "/unread-count")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# PATCH /api/v1/notifications/{notificationId}/read — 읽음 처리
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mark_as_read_success(client: AsyncClient):
    """읽음 처리 성공 — is_read가 True로 변경되고 commit 호출."""
    headers, uid = _auth_headers()
    notification = _FakeNotification(user_id=uid, is_read=False)

    override, mock_db = _mock_db_single(notification)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NOTIFICATION_URL}/{notification.id}/read", headers=headers
    )

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["data"] is None
    assert notification.is_read is True
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_mark_as_read_not_found(client: AsyncClient):
    """존재하지 않는 알림 읽음 처리 시 404."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_single(None)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NOTIFICATION_URL}/{uuid.uuid4()}/read", headers=headers
    )

    assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_mark_as_read_forbidden(client: AsyncClient):
    """다른 사용자의 알림 읽음 처리 시 403."""
    headers, _ = _auth_headers()
    other_user = uuid.uuid4()
    notification = _FakeNotification(user_id=other_user)

    override, _ = _mock_db_single(notification)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NOTIFICATION_URL}/{notification.id}/read", headers=headers
    )

    assert resp.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_mark_as_read_no_auth(client: AsyncClient):
    """인증 없이 읽음 처리 시 401."""
    resp = await client.patch(f"{NOTIFICATION_URL}/{uuid.uuid4()}/read")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# DELETE /api/v1/notifications/{notificationId} — 삭제
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_notification_success(client: AsyncClient):
    """삭제 성공 — deleted_at이 설정되고 commit 호출."""
    headers, uid = _auth_headers()
    notification = _FakeNotification(user_id=uid)
    assert notification.deleted_at is None

    override, mock_db = _mock_db_single(notification)
    app.dependency_overrides[get_db] = override

    resp = await client.delete(f"{NOTIFICATION_URL}/{notification.id}", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["data"] is None
    assert notification.deleted_at is not None
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_notification_not_found(client: AsyncClient):
    """존재하지 않는 알림 삭제 시 404."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_single(None)
    app.dependency_overrides[get_db] = override

    resp = await client.delete(f"{NOTIFICATION_URL}/{uuid.uuid4()}", headers=headers)

    assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_delete_notification_forbidden(client: AsyncClient):
    """다른 사용자의 알림 삭제 시 403."""
    headers, _ = _auth_headers()
    other_user = uuid.uuid4()
    notification = _FakeNotification(user_id=other_user)

    override, _ = _mock_db_single(notification)
    app.dependency_overrides[get_db] = override

    resp = await client.delete(f"{NOTIFICATION_URL}/{notification.id}", headers=headers)

    assert resp.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_delete_notification_no_auth(client: AsyncClient):
    """인증 없이 삭제 시 401."""
    resp = await client.delete(f"{NOTIFICATION_URL}/{uuid.uuid4()}")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# POST /api/v1/notifications/stream-ticket — 티켓 발급
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_stream_ticket_success(client: AsyncClient):
    """Bearer 인증으로 스트림 티켓 발급 성공."""
    headers, _ = _auth_headers()

    mock_redis = AsyncMock()

    async def _override():
        yield mock_redis

    app.dependency_overrides[get_cache_redis] = _override

    resp = await client.post(NOTIFICATION_URL + "/stream-ticket", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    ticket = resp.json()["data"]["ticket"]
    assert ticket  # UUID 문자열이 반환됨
    mock_redis.set.assert_awaited_once()
    key_arg = mock_redis.set.call_args[0][0]
    assert key_arg == f"stream_ticket:{ticket}"
    assert mock_redis.set.call_args.kwargs["ex"] == 30


@pytest.mark.asyncio
async def test_issue_stream_ticket_no_auth(client: AsyncClient):
    """인증 없이 티켓 발급 시 401."""
    resp = await client.post(NOTIFICATION_URL + "/stream-ticket")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# GET /api/v1/notifications/stream — SSE 티켓 인증
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stream_no_ticket(client: AsyncClient):
    """ticket 쿼리 파라미터 없이 SSE 연결 시 422."""
    resp = await client.get(NOTIFICATION_URL + "/stream")
    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.asyncio
async def test_stream_invalid_ticket(client: AsyncClient):
    """존재하지 않거나 만료된 티켓으로 SSE 연결 시 401."""
    mock_redis = AsyncMock()
    mock_redis.get.return_value = None  # 티켓 없음

    async def _override():
        yield mock_redis

    app.dependency_overrides[get_cache_redis] = _override

    resp = await client.get(
        NOTIFICATION_URL + "/stream", params={"ticket": str(uuid.uuid4())}
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_stream_valid_ticket_keeps_ticket_and_opens_sse():
    """유효한 ticket이면 SSE 스트림을 열고, ticket은 삭제하지 않는다."""
    user_id = uuid.uuid4()
    cache_redis = AsyncMock()
    cache_redis.get.return_value = str(user_id)
    cache_redis.delete = AsyncMock()

    class _FakePubSub:
        def __init__(self) -> None:
            self.subscribed = []
            self.unsubscribed = []
            self.closed = False

        async def subscribe(self, channel: str) -> None:
            self.subscribed.append(channel)

        async def get_message(self, ignore_subscribe_messages=True, timeout=25.0):
            return None

        async def unsubscribe(self, channel: str) -> None:
            self.unsubscribed.append(channel)

        async def aclose(self) -> None:
            self.closed = True

    fake_pubsub = _FakePubSub()
    pubsub_redis = MagicMock()
    pubsub_redis.pubsub.return_value = fake_pubsub

    response = await notification_router.stream_notifications(
        ticket="ticket-1",
        cache_redis=cache_redis,
        pubsub_redis=pubsub_redis,
    )

    assert response.media_type == "text/event-stream"
    assert response.headers["X-Accel-Buffering"] == "no"
    cache_redis.get.assert_awaited_once_with("stream_ticket:ticket-1")
    cache_redis.delete.assert_not_awaited()

    first_chunk = await anext(response.body_iterator)
    assert first_chunk == ": ping\n\n"
    assert fake_pubsub.subscribed == [f"notify:user:{user_id}"]

    await response.body_iterator.aclose()
    assert fake_pubsub.unsubscribed == [f"notify:user:{user_id}"]
    assert fake_pubsub.closed is True
