import asyncio
import uuid

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid
from app.core.exceptions import InvalidTokenException
from app.core.redis import get_cache_redis, get_pubsub_redis
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.notification.schemas import (
    NotificationListData,
    StreamTicketData,
    UnreadCountData,
)
from app.domains.notification.services.notification_service import (
    delete_notification,
    get_notifications,
    get_unread_count,
    mark_as_read,
)

router = APIRouter()

_STREAM_TICKET_TTL = 30


@router.get(
    "/",
    response_model=BaseResponse[NotificationListData],
    status_code=status.HTTP_200_OK,
)
async def list_notifications(
    page: int = Query(default=1, ge=1, description="조회할 페이지 번호"),
    size: int = Query(default=20, ge=1, le=100, description="페이지 크기"),
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[NotificationListData]:
    """현재 사용자의 알림 목록을 조회합니다."""
    result = await get_notifications(db, user_id, page, size)
    return BaseResponse(data=result)


@router.get(
    "/unread-count",
    response_model=BaseResponse[UnreadCountData],
    status_code=status.HTTP_200_OK,
)
async def get_unread_count_endpoint(
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[UnreadCountData]:
    """현재 사용자의 미확인 알림 수를 조회합니다."""
    result = await get_unread_count(db, user_id)
    return BaseResponse(data=result)


@router.patch(
    "/{notificationId}/read",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def mark_notification_read(
    notificationId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[None]:
    """알림을 읽음 처리합니다."""
    await mark_as_read(db, notificationId, user_id)
    return BaseResponse(data=None)


@router.delete(
    "/{notificationId}",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def delete_notification_endpoint(
    notificationId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[None]:
    """알림을 soft delete 처리합니다."""
    await delete_notification(db, notificationId, user_id)
    return BaseResponse(data=None)


@router.post(
    "/stream-ticket",
    response_model=BaseResponse[StreamTicketData],
    status_code=status.HTTP_200_OK,
)
async def issue_stream_ticket(
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[StreamTicketData]:
    """
    SSE 연결 전에 사용할 stream ticket을 발급합니다.

    브라우저 `EventSource`는 Authorization 헤더를 직접 붙일 수 없어서,
    먼저 Bearer 인증으로 ticket을 발급받은 뒤 `/stream?ticket=...`에 연결합니다.
    이 ticket은 TTL 동안 유효하며, TTL이 남아 있는 동안에는 재연결에도 사용할 수 있습니다.
    """
    ticket = str(uuid.uuid4())
    await redis.set(f"stream_ticket:{ticket}", str(user_id), ex=_STREAM_TICKET_TTL)
    return BaseResponse(data=StreamTicketData(ticket=ticket))


@router.get("/stream")
async def stream_notifications(
    ticket: str = Query(
        ...,
        description="`POST /stream-ticket`으로 발급받고 TTL 동안 사용할 수 있는 stream ticket",
    ),
    cache_redis: Redis = Depends(get_cache_redis),
    pubsub_redis: Redis = Depends(get_pubsub_redis),
) -> StreamingResponse:
    """
    stream ticket으로 SSE 연결을 엽니다.

    현재 구현은 ticket을 조회만 하고 삭제하지 않으므로,
    TTL이 남아 있는 동안에는 브라우저 `EventSource` 자동 재연결에도 같은 ticket을 재사용할 수 있습니다.
    """
    ticket_key = f"stream_ticket:{ticket}"
    user_id_str = await cache_redis.get(ticket_key)
    if not user_id_str:
        raise InvalidTokenException()

    try:
        user_id = uuid.UUID(user_id_str)
    except ValueError as exc:
        raise InvalidTokenException() from exc

    channel = f"notify:user:{user_id}"

    async def event_generator():
        ps = pubsub_redis.pubsub()
        await ps.subscribe(channel)
        try:
            yield ": ping\n\n"
            while True:
                msg = await ps.get_message(ignore_subscribe_messages=True, timeout=25.0)
                if msg and msg["type"] == "message":
                    yield f"data: {msg['data']}\n\n"
                else:
                    yield ": ping\n\n"
        except (GeneratorExit, asyncio.CancelledError):
            pass
        finally:
            await ps.unsubscribe(channel)
            await ps.aclose()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )
