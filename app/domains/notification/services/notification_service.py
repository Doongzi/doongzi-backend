import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.notification.exceptions import (
    NotificationNotFoundException,
    NotificationPermissionException,
)
from app.domains.notification.schemas import (
    NotificationData,
    NotificationListData,
    UnreadCountData,
)
from app.models.notification import Notification

logger = logging.getLogger("notification.service")


async def get_notifications(
    db: AsyncSession,
    user_id: uuid.UUID,
    page: int,
    size: int,
) -> NotificationListData:
    """
    사용자의 알림 목록을 최신순으로 페이지네이션하여 반환합니다.

    Input:
        db (AsyncSession): 데이터베이스 세션
        user_id (uuid.UUID): 현재 인증된 사용자 ID
        page (int): 페이지 번호 (1부터 시작)
        size (int): 페이지당 항목 수

    Output:
        NotificationListData: 알림 목록, 전체 수, 현재 페이지, 페이지 크기

    Exception:
        없음

    Description:
        - soft delete된 알림(deleted_at IS NOT NULL)은 제외합니다.
        - created_at 내림차순으로 정렬합니다.
        - 전체 개수는 COUNT 서브쿼리로 한 번에 조회합니다.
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

    return NotificationListData(
        notifications=[NotificationData.model_validate(n) for n in notifications],
        total=total,
        page=page,
        size=size,
    )


async def get_unread_count(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> UnreadCountData:
    """
    사용자의 읽지 않은 알림 수를 반환합니다.

    Input:
        db (AsyncSession): 데이터베이스 세션
        user_id (uuid.UUID): 현재 인증된 사용자 ID

    Output:
        UnreadCountData: 읽지 않은 알림 수

    Exception:
        없음

    Description:
        - soft delete된 알림은 제외합니다.
        - is_read=False인 알림만 집계합니다.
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
    알림을 읽음 처리합니다.

    Input:
        db (AsyncSession): 데이터베이스 세션
        notification_id (uuid.UUID): 읽음 처리할 알림 ID
        user_id (uuid.UUID): 현재 인증된 사용자 ID

    Output:
        None: 결과값 없음

    Exception:
        NotificationNotFoundException(404): 알림이 존재하지 않거나 이미 삭제된 경우
        NotificationPermissionException(403): 다른 사용자의 알림에 접근한 경우

    Description:
        - soft delete된 알림은 조회 불가합니다.
        - 소유권 검증 후 is_read를 True로 변경합니다.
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
    알림을 soft delete 처리합니다.

    Input:
        db (AsyncSession): 데이터베이스 세션
        notification_id (uuid.UUID): 삭제할 알림 ID
        user_id (uuid.UUID): 현재 인증된 사용자 ID

    Output:
        None: 결과값 없음

    Exception:
        NotificationNotFoundException(404): 알림이 존재하지 않거나 이미 삭제된 경우
        NotificationPermissionException(403): 다른 사용자의 알림에 접근한 경우

    Description:
        - soft delete된 알림은 조회 불가합니다.
        - 소유권 검증 후 deleted_at을 현재 시각으로 설정합니다.
    """
    notification = await _get_notification_or_404(db, notification_id)
    _check_ownership(notification, user_id)
    notification.deleted_at = datetime.now(timezone.utc)
    await db.commit()


async def _get_notification_or_404(
    db: AsyncSession,
    notification_id: uuid.UUID,
) -> Notification:
    """soft delete되지 않은 알림을 조회하거나 404를 발생시킵니다."""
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
    """알림 소유권을 검증합니다. 소유자가 아니면 403을 발생시킵니다."""
    if notification.user_id != user_id:
        raise NotificationPermissionException()
