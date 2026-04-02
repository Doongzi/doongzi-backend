import uuid

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid
from app.core.redis import get_cache_redis, get_pubsub_redis
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.notification.schemas import (
    NotificationListData,
    StreamTicketData,
    UnreadCountData,
)
from app.domains.notification.services.notification_service import (
    build_notification_event_stream,
    create_stream_ticket,
    delete_notification,
    get_notifications,
    get_unread_count,
    mark_as_read,
    resolve_stream_user_id,
)

router = APIRouter()


@router.get(
    "/",
    response_model=BaseResponse[NotificationListData],
    status_code=status.HTTP_200_OK,
)
async def list_notifications(
    page: int = Query(default=1, ge=1, description="알림 조회 페이지 번호"),
    size: int = Query(default=20, ge=1, le=100, description="페이지당 알림 개수"),
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[NotificationListData]:
    """
    Input:
        - page (int): 조회할 페이지 번호
        - size (int): 페이지당 알림 개수
        - db (AsyncSession): 데이터베이스 세션
        - user_id (uuid.UUID): 인증된 사용자 ID (토큰 의존성 주입)

    Output:
        BaseResponse[NotificationListData]: 알림 목록 및 페이지네이션 메타 데이터

    Exception:
        - MissingTokenException(401): Authorization 헤더가 없는 경우
        - WrongTokenTypeException(401): 리프레시 토큰이 전달된 경우
        - InvalidTokenException(401): 액세스 토큰이 유효하지 않은 경우

    Description:
        인증된 사용자의 알림 목록을 최신순으로 조회합니다.
        soft delete된 알림은 결과에서 제외됩니다.
    """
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
    """
    Input:
        - db (AsyncSession): 데이터베이스 세션
        - user_id (uuid.UUID): 인증된 사용자 ID (토큰 의존성 주입)

    Output:
        BaseResponse[UnreadCountData]: 읽지 않은 알림 수

    Exception:
        - MissingTokenException(401): Authorization 헤더가 없는 경우
        - WrongTokenTypeException(401): 리프레시 토큰이 전달된 경우
        - InvalidTokenException(401): 액세스 토큰이 유효하지 않은 경우

    Description:
        인증된 사용자의 읽지 않은 알림 개수를 반환합니다.
        soft delete된 알림은 집계에서 제외됩니다.
    """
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
    """
    Input:
        - notificationId (uuid.UUID): 읽음 처리할 알림 ID
        - db (AsyncSession): 데이터베이스 세션
        - user_id (uuid.UUID): 인증된 사용자 ID (토큰 의존성 주입)

    Output:
        BaseResponse[None]: 읽음 처리 성공 응답

    Exception:
        - MissingTokenException(401): Authorization 헤더가 없는 경우
        - WrongTokenTypeException(401): 리프레시 토큰이 전달된 경우
        - InvalidTokenException(401): 액세스 토큰이 유효하지 않은 경우
        - NotificationNotFoundException(404): 알림이 존재하지 않거나 이미 삭제된 경우
        - NotificationPermissionException(403): 본인의 알림이 아닌 경우

    Description:
        인증된 사용자의 알림 1건을 읽음 상태로 변경합니다.
    """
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
    """
    Input:
        - notificationId (uuid.UUID): 삭제할 알림 ID
        - db (AsyncSession): 데이터베이스 세션
        - user_id (uuid.UUID): 인증된 사용자 ID (토큰 의존성 주입)

    Output:
        BaseResponse[None]: 삭제 성공 응답

    Exception:
        - MissingTokenException(401): Authorization 헤더가 없는 경우
        - WrongTokenTypeException(401): 리프레시 토큰이 전달된 경우
        - InvalidTokenException(401): 액세스 토큰이 유효하지 않은 경우
        - NotificationNotFoundException(404): 알림이 존재하지 않거나 이미 삭제된 경우
        - NotificationPermissionException(403): 본인의 알림이 아닌 경우

    Description:
        인증된 사용자의 알림 1건을 soft delete 처리합니다.
    """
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
    Input:
        - user_id (uuid.UUID): 인증된 사용자 ID (토큰 의존성 주입)
        - redis (Redis): stream ticket 저장용 cache Redis 클라이언트

    Output:
        BaseResponse[StreamTicketData]: 새로 발급된 SSE 연결용 stream ticket

    Exception:
        - MissingTokenException(401): Authorization 헤더가 없는 경우
        - WrongTokenTypeException(401): 리프레시 토큰이 전달된 경우
        - InvalidTokenException(401): 액세스 토큰이 유효하지 않은 경우

    Description:
        SSE 연결 전에 사용할 짧은 TTL의 stream ticket을 발급합니다.
        브라우저 EventSource가 Bearer 헤더를 직접 보낼 수 없어
        ticket 기반 인증으로 우회합니다.
    """
    ticket = await create_stream_ticket(redis, user_id)
    return BaseResponse(data=StreamTicketData(ticket=ticket))


@router.get("/stream")
async def stream_notifications(
    ticket: str = Query(
        ...,
        description="`POST /stream-ticket`에서 발급받은 TTL 기반 stream ticket",
    ),
    cache_redis: Redis = Depends(get_cache_redis),
    pubsub_redis: Redis = Depends(get_pubsub_redis),
) -> StreamingResponse:
    """
    Input:
        - ticket (str): `/stream-ticket`에서 발급받은 stream ticket
        - cache_redis (Redis): ticket 검증용 cache Redis 클라이언트
        - pubsub_redis (Redis): 알림 pub/sub 구독용 Redis 클라이언트

    Output:
        StreamingResponse: `text/event-stream` 형식의 SSE 응답

    Exception:
        - InvalidTokenException(401): ticket이 없거나, 만료되었거나, 형식이 잘못된 경우

    Description:
        stream ticket을 검증하고 해당 사용자에 대한 SSE 연결을 개시합니다.
        실제 이벤트 생성과 keepalive 처리는 서비스 레이어에 위임합니다.
    """
    user_id = await resolve_stream_user_id(cache_redis, ticket)

    return StreamingResponse(
        build_notification_event_stream(pubsub_redis, user_id),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no"},
    )
