from __future__ import annotations
from typing import TYPE_CHECKING
import uuid
from sqlalchemy import String, ForeignKey, Enum, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .enums import NotificationReferenceTypeEnum
from .base import TimestampMixin, Base

if TYPE_CHECKING:
    from .user import User
    from .nest import Nest


class Notification(Base, TimestampMixin):
    """
    사용자 알림 모델입니다.

    Description:
        - 문서 발급 완료 등 비동기 작업 결과를 사용자에게 알려주기 위한 모델입니다.
        - reference_type과 reference_id로 알림의 원인이 된 리소스를 다형성 참조합니다.
        - 사용자 탈퇴 시 알림도 함께 삭제됩니다 (CASCADE).
        - 둥지 삭제 시 알림은 유지하되 nest_id만 NULL로 변경됩니다 (SET NULL).
    """

    __tablename__ = "notification"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # 사용자 탈퇴 시 알림도 함께 삭제
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE")
    )
    # 둥지 삭제 시 알림은 유지하되 참조만 해제
    nest_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("nest.id", ondelete="SET NULL")
    )

    # 다형성 참조 — FK 없이 알림 원인 리소스를 가리킴
    reference_type: Mapped[NotificationReferenceTypeEnum | None] = mapped_column(
        Enum(NotificationReferenceTypeEnum, native_enum=False)
    )
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    title: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(String(100))
    is_read: Mapped[bool] = mapped_column(default=False, server_default="false")

    user: Mapped["User"] = relationship(back_populates="notifications")
    nest: Mapped["Nest | None"] = relationship(back_populates="notifications")
