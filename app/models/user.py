from __future__ import annotations
from typing import TYPE_CHECKING
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Text, ForeignKey, Enum, DateTime, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .enums import ProviderEnum, IssueTypeEnum, UserRoleEnum
from .base import TimestampMixin, Base

# Nest 모델과의 순환 참조를 방지하기 위한 설정
if TYPE_CHECKING:
    from .nest import Nest
    from .notification import Notification


class User(Base, TimestampMixin):
    __tablename__ = "user"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str | None] = mapped_column(String(100), unique=True)
    password: Mapped[str | None] = mapped_column(String(255))
    nickname: Mapped[str] = mapped_column(String(30), unique=True)
    provider: Mapped[ProviderEnum] = mapped_column(
        Enum(ProviderEnum, native_enum=False)
    )
    role: Mapped[UserRoleEnum] = mapped_column(
        Enum(UserRoleEnum, native_enum=False),
        default=UserRoleEnum.USER,
        server_default=text(f"'{UserRoleEnum.USER.value}'"),
    )
    social_id: Mapped[str | None] = mapped_column(String(255))
    profile_url: Mapped[str | None] = mapped_column(String(255))
    terms_agreed: Mapped[bool] = mapped_column(
        default=False, server_default=text("false")
    )
    privacy_agreed: Mapped[bool] = mapped_column(
        default=False, server_default=text("false")
    )
    marketing_agreed: Mapped[bool] = mapped_column(
        default=False, server_default=text("false")
    )

    # 특정 사용자에 속한 둥지, 이슈 정보 (양방향)
    nests: Mapped[list["Nest"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    issues: Mapped[list["Issue"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Issue(Base):
    __tablename__ = "issue"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # 회원 탈퇴 시 이슈는 삭제하지 않고 user_id만 NULL로 변경하도록 SET NULL로 설정
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL")
    )

    type: Mapped[IssueTypeEnum] = mapped_column(Enum(IssueTypeEnum, native_enum=False))
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    # 특정 이슈에 속한 사용자 정보 (양방향)
    user: Mapped["User | None"] = relationship(back_populates="issues")
