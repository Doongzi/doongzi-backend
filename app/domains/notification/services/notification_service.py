import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timezone

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InvalidTokenException
from app.domains.notification.exceptions import (
    NotificationNotFoundException,
    NotificationPermissionException,
)
from app.domains.notification.schemas import (
    NotificationIssuanceData,
    NotificationData,
    NotificationListData,
    UnreadCountData,
)
from app.models.enums import NotificationReferenceTypeEnum
from app.models.issuance import IssuanceTask
from app.models.notification import Notification

logger = logging.getLogger("notification.service")
STREAM_TICKET_TTL = 30


async def get_notifications(
    db: AsyncSession,
    user_id: uuid.UUID,
    page: int,
    size: int,
) -> NotificationListData:
    """
    Input:
        - db (AsyncSession): 비동기 DB 세션
        - user_id (uuid.UUID): 알림 조회 대상 사용자 ID
        - page (int): 조회할 페이지 번호 (1 이상)
        - size (int): 페이지당 알림 개수

    Output:
        NotificationListData: 알림 목록, 총 개수, 페이지 정보

    Exception:
        없음

    Description:
        soft delete되지 않은 사용자의 알림 목록을 최신순으로 조회합니다.
        페이지네이션 total count를 함께 계산해 응답 DTO로 반환합니다.
    """
    base_filter = (
        Notification.user_id == user_id,
        Notification.deleted_at.is_(None),
    )

    count_result = await db.execute(
        select(func.count()).select_from(Notification).where(*base_filter)
    )
    total = count_result.scalar_one()

    offset = (page - 1) * size
    rows_result = await db.execute(
        select(Notification)
        .where(*base_filter)
        .order_by(Notification.created_at.desc())
        .offset(offset)
        .limit(size)
    )
    notifications = rows_result.scalars().all()
    issuance_by_id = await _get_issuance_data_by_reference_id(db, notifications)

    return NotificationListData(
        notifications=[_to_notification_data(n, issuance_by_id) for n in notifications],
        total=total,
        page=page,
        size=size,
    )


async def _get_issuance_data_by_reference_id(
    db: AsyncSession,
    notifications: list[Notification],
) -> dict[uuid.UUID, NotificationIssuanceData]:
    issuance_ids = {
        n.reference_id
        for n in notifications
        if n.reference_type == NotificationReferenceTypeEnum.ISSUANCE
        and n.reference_id is not None
    }
    if not issuance_ids:
        return {}

    result = await db.execute(
        select(IssuanceTask).where(IssuanceTask.id.in_(issuance_ids))
    )
    tasks = result.scalars().all()
    return {
        task.id: NotificationIssuanceData(
            task_id=task.id,
            document_type=task.document_type,
            status=task.status,
            error_code=task.error_code,
            source_status_id=task.source_status_id,
            source_item_key=task.source_item_key,
            change_status=task.change_status,
        )
        for task in tasks
    }


def _to_notification_data(
    notification: Notification,
    issuance_by_id: dict[uuid.UUID, NotificationIssuanceData],
) -> NotificationData:
    data = NotificationData.model_validate(notification)
    if notification.reference_id is None:
        return data

    return data.model_copy(
        update={"issuance": issuance_by_id.get(notification.reference_id)}
    )


async def create_stream_ticket(redis: Redis, user_id: uuid.UUID) -> str:
    """
    Input:
        - redis (Redis): stream ticket 저장용 cache Redis 클라이언트
        - user_id (uuid.UUID): SSE 연결 대상 사용자 ID

    Output:
        str: 새로 발급한 stream ticket UUID 문자열

    Exception:
        - RedisError: Redis set 작업에 실패한 경우 상위 호출부로 전파될 수 있음

    Description:
        SSE 연결 전에 사용할 짧은 TTL의 stream ticket을 생성합니다.
        `stream_ticket:{ticket} -> user_id` 형태로 cache Redis에 저장하며,
        ticket 자체는 UUID 문자열로 발급합니다.
    """
    ticket = str(uuid.uuid4())
    await redis.set(f"stream_ticket:{ticket}", str(user_id), ex=STREAM_TICKET_TTL)
    return ticket


async def resolve_stream_user_id(cache_redis: Redis, ticket: str) -> uuid.UUID:
    """
    Input:
        - cache_redis (Redis): stream ticket 조회용 cache Redis 클라이언트
        - ticket (str): 클라이언트가 전달한 stream ticket

    Output:
        uuid.UUID: ticket에 매핑된 사용자 ID

    Exception:
        - InvalidTokenException(401): ticket이 존재하지 않거나, 만료되었거나, UUID 변환에 실패한 경우

    Description:
        stream ticket을 검증해 SSE 연결 대상 사용자 ID를 복원합니다.
        Redis에 값이 없으면 만료 또는 잘못된 ticket으로 간주하고 인증 예외를 발생시킵니다.
    """
    user_id_str = await cache_redis.get(f"stream_ticket:{ticket}")
    if not user_id_str:
        raise InvalidTokenException()

    try:
        return uuid.UUID(user_id_str)
    except ValueError as exc:
        raise InvalidTokenException() from exc


async def build_notification_event_stream(
    pubsub_redis: Redis, user_id: uuid.UUID
) -> AsyncGenerator[str, None]:
    """
    Input:
        - pubsub_redis (Redis): 알림 pub/sub 구독용 Redis 클라이언트
        - user_id (uuid.UUID): 구독 대상 사용자 ID

    Output:
        AsyncGenerator[str, None]: SSE payload 문자열을 순차적으로 내보내는 async generator

    Exception:
        - GeneratorExit: 클라이언트 연결이 종료된 경우 발생할 수 있음
        - asyncio.CancelledError: 서버가 스트림 작업을 취소한 경우 발생할 수 있음

    Description:
        사용자별 notification Redis 채널을 구독하고, 수신한 메시지를 SSE 포맷으로 변환해 전달합니다.
        연결 유지를 위해 최초 1회와 주기적으로 keepalive ping을 전송하며,
        종료 시에는 unsubscribe와 pubsub close를 반드시 수행합니다.
    """
    channel = f"notify:user:{user_id}"
    pubsub = pubsub_redis.pubsub()
    await pubsub.subscribe(channel)
    try:
        yield ": ping\n\n"
        while True:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=25.0)
            if msg and msg["type"] == "message":
                yield f"data: {msg['data']}\n\n"
            else:
                yield ": ping\n\n"
    except (GeneratorExit, asyncio.CancelledError):
        pass
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()


async def get_unread_count(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> UnreadCountData:
    """
    Input:
        - db (AsyncSession): 비동기 DB 세션
        - user_id (uuid.UUID): 알림 조회 대상 사용자 ID

    Output:
        UnreadCountData: 읽지 않은 알림 개수

    Exception:
        없음

    Description:
        soft delete되지 않고, is_read=False인 알림 개수를 집계합니다.
    """
    result = await db.execute(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.is_read.is_(False),
            Notification.deleted_at.is_(None),
        )
    )
    count = result.scalar_one()
    return UnreadCountData(count=count)


async def mark_as_read(
    db: AsyncSession,
    notification_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """
    Input:
        - db (AsyncSession): 비동기 DB 세션
        - notification_id (uuid.UUID): 읽음 처리할 알림 ID
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        없음

    Exception:
        - NotificationNotFoundException(404): 알림이 없거나 이미 삭제된 경우
        - NotificationPermissionException(403): 본인 알림이 아닌 경우

    Description:
        삭제되지 않은 알림 1건을 조회한 뒤 소유권을 검증하고,
        is_read를 True로 변경한 후 커밋합니다.
    """
    notification = await _get_notification_or_404(db, notification_id)
    _check_ownership(notification, user_id)
    notification.is_read = True
    await db.commit()


async def delete_notification(
    db: AsyncSession,
    notification_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """
    Input:
        - db (AsyncSession): 비동기 DB 세션
        - notification_id (uuid.UUID): 삭제할 알림 ID
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        없음

    Exception:
        - NotificationNotFoundException(404): 알림이 없거나 이미 삭제된 경우
        - NotificationPermissionException(403): 본인 알림이 아닌 경우

    Description:
        삭제되지 않은 알림 1건을 조회한 뒤 소유권을 검증하고,
        deleted_at에 현재 시각을 기록해 soft delete 처리합니다.
    """
    notification = await _get_notification_or_404(db, notification_id)
    _check_ownership(notification, user_id)
    notification.deleted_at = datetime.now(timezone.utc)
    await db.commit()


async def _get_notification_or_404(
    db: AsyncSession,
    notification_id: uuid.UUID,
) -> Notification:
    """
    Input:
        - db (AsyncSession): 비동기 DB 세션
        - notification_id (uuid.UUID): 조회할 알림 ID

    Output:
        Notification: 삭제되지 않은 알림 ORM 객체

    Exception:
        - NotificationNotFoundException(404): 알림이 없거나 이미 삭제된 경우

    Description:
        soft delete되지 않은 알림만 조회합니다.
        조건에 맞는 알림이 없으면 404 예외를 발생시킵니다.
    """
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.deleted_at.is_(None),
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise NotificationNotFoundException()
    return notification


def _check_ownership(notification: Notification, user_id: uuid.UUID) -> None:
    """
    Input:
        - notification (Notification): 소유권을 확인할 알림 ORM 객체
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        없음

    Exception:
        - NotificationPermissionException(403): 알림 소유자가 아닌 경우

    Description:
        알림의 user_id와 요청 user_id가 일치하는지 검증합니다.
        일치하지 않으면 접근 권한 예외를 발생시킵니다.
    """
    if notification.user_id != user_id:
        raise NotificationPermissionException()
