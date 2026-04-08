from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Enum, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import ChecklistStatusEnum

if TYPE_CHECKING:
    from .nest import Nest


class ChecklistStatus(Base, TimestampMixin):
    __tablename__ = "checklist_status"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nest.id", ondelete="CASCADE")
    )
    item_key: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[ChecklistStatusEnum] = mapped_column(
        Enum(ChecklistStatusEnum, native_enum=False, length=10),
        default=ChecklistStatusEnum.TODO,
        server_default=f"'{ChecklistStatusEnum.TODO.value}'",
    )

    nest: Mapped["Nest"] = relationship(back_populates="statuses")
