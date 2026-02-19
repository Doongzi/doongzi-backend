from sqlalchemy import Column, String, Integer, ForeignKey, Boolean, Enum
from sqlalchemy.dialects.postgresql import UUID, JSONB
import uuid
from .enums import StageEnum, PriorityEnum
from .base import TimestampMixin, Base


class ChecklistItem(Base, TimestampMixin):
    __tablename__ = "checklist_item"
    id = Column(Integer, primary_key=True, autoincrement=True)
    stage = Column(Enum(StageEnum, native_enum=False), nullable=False)
    title = Column(String(100), nullable=False)
    content = Column(JSONB, nullable=False)
    priority = Column(Enum(PriorityEnum), default=PriorityEnum.REQUIRED, nullable=False)


class ChecklistStatus(Base, TimestampMixin):
    __tablename__ = "checklist_status"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # 매물 삭제 시 해당 매물의 진행 상황 데이터도 함께 삭제하도록 CASCADE로 설정
    nest_id = Column(
        UUID(as_uuid=True), ForeignKey("nest.id", on_delete="CASCADE"), nullable=False
    )
    # 마스터 체크리스트 항목 삭제 시 연관된 진행 상황 데이터도 함께 삭제하도록 CASCADE로 설정
    item_id = Column(
        Integer, ForeignKey("checklist_item.id", on_delete="CASCADE"), nullable=False
    )

    is_checked = Column(Boolean, default=False, nullable=False)
