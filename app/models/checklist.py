from __future__ import annotations
from typing import TYPE_CHECKING, Any
import uuid
from sqlalchemy import String, ForeignKey, Enum, text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .enums import ChecklistStatusEnum, PriorityEnum, StageEnum
from .base import TimestampMixin, Base

# Nest 모델과의 순환 참조를 방지하기 위한 설정
if TYPE_CHECKING:
    from .nest import Nest


class ChecklistItem(Base, TimestampMixin):
    __tablename__ = "checklist_item"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    stage: Mapped[StageEnum] = mapped_column(Enum(StageEnum, native_enum=False))
    title: Mapped[str] = mapped_column(String(100))
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    priority: Mapped[PriorityEnum] = mapped_column(
        Enum(PriorityEnum, native_enum=False),
        default=PriorityEnum.REQUIRED,
        server_default=text(f"'{PriorityEnum.REQUIRED.value}'"),
    )
    # 그룹 부모 항목. NULL이면 최상위 항목
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("checklist_item.id", ondelete="SET NULL"), nullable=True
    )


class ChecklistStatus(Base, TimestampMixin):
    __tablename__ = "checklist_status"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # 매물 삭제 시 해당 매물의 진행 상황 데이터도 함께 삭제하도록 CASCADE로 설정
    nest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nest.id", ondelete="CASCADE")
    )
    # 마스터 체크리스트 항목 삭제 시 연관된 진행 상황 데이터도 함께 삭제하도록 CASCADE로 설정
    # 마이그레이션 기간 공존. 팩토리 기반 신규 행은 NULL.
    item_id: Mapped[int | None] = mapped_column(
        ForeignKey("checklist_item.id", ondelete="CASCADE"), nullable=True
    )
    # 팩토리 파이프라인 기반 항목 식별 키. 마이그레이션 기간 동안 nullable 허용.
    item_key: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # 체크리스트 진행 상태. 마이그레이션 기간 동안 nullable 허용.
    status: Mapped[ChecklistStatusEnum | None] = mapped_column(
        Enum(ChecklistStatusEnum, native_enum=False, length=10), nullable=True
    )

    is_checked: Mapped[bool] = mapped_column(default=False, server_default="false")

    # 특정 체크리스트 상태에 속한 둥지 정보 (양방향)
    nest: Mapped["Nest"] = relationship(back_populates="statuses")
    # 특정 진행 상황의 체크리스트 항목 정보 (단방향)
    item: Mapped["ChecklistItem"] = relationship()
