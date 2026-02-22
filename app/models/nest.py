from __future__ import annotations
from typing import TYPE_CHECKING
import uuid
from sqlalchemy import String, Text, ForeignKey, Enum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .enums import PropertyTypeEnum
from .base import TimestampMixin, Base

# 순환 참조를 방지하기 위해 린터가 타입을 검사할 때만 임포트합니다.
if TYPE_CHECKING:
    from .user import User
    from .checklist import ChecklistStatus, ChecklistItem
    from .analysis import File, LLMReport


class PropertyType(Base):
    __tablename__ = "property_type"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[PropertyTypeEnum] = mapped_column(
        Enum(PropertyTypeEnum, native_enum=False)
    )
    name: Mapped[str] = mapped_column(String(20))

    @classmethod
    def seed(cls, session):
        """초기 데이터를 DB에 밀어넣을 때 사용하는 헬퍼 메서드"""
        for e in PropertyTypeEnum:
            exists = session.query(cls).filter_by(code=e).first()
            if not exists:
                session.add(cls(code=e, name=e.name_ko))
        session.commit()


class Nest(Base, TimestampMixin):
    __tablename__ = "nest"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # 회원 탈퇴 시 매물도 영구 삭제하도록 CASCADE로 설정
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", on_delete="CASCADE")
    )
    # 주택 유형 삭제는 매물에 영향을 주지 않도록 RESTRICT로 설정
    type_id: Mapped[int] = mapped_column(
        ForeignKey("property_type.id", on_delete="RESTRICT")
    )

    address_road: Mapped[str] = mapped_column(String(255))
    address_detail: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(100))
    deposit: Mapped[int | None] = mapped_column()
    rent: Mapped[int | None] = mapped_column()
    memo: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(String(100))

    # 특정 둥지에 속한 사용자 정보, 체크리스트 진행 상황 정보, 파일 정보, AI 보고서 정보 (양방향)
    user: Mapped["User"] = relationship(back_populates="nests")
    statuses: Mapped[list["ChecklistStatus"]] = relationship(
        back_populates="nest", cascade="all, delete-orphan"
    )
    files: Mapped[list["File"]] = relationship(back_populates="nest")
    reports: Mapped[list["LLMReport"]] = relationship(back_populates="nest")
    # 특정 둥지의 주택 유형 정보 (단방향)
    property_type: Mapped["PropertyType"] = relationship()


class TypeItemMapping(Base):
    __tablename__ = "type_item_mapping"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # 주택 유형 삭제 시 해당 매핑 정보도 함께 삭제하도록 CASCADE로 설정
    type_id: Mapped[int] = mapped_column(
        ForeignKey("property_type.id", on_delete="CASCADE")
    )
    # 체크리스트 항목 삭제 시 해당 매핑 정보도 함께 삭제하도록 CASCADE로 설정
    item_id: Mapped[int] = mapped_column(
        ForeignKey("checklist_item.id", on_delete="CASCADE")
    )

    # 특정 매핑 정보에 속한 주택 유형 정보와 체크리스트 항목 정보 (단방향)
    property_type: Mapped["PropertyType"] = relationship()
    item: Mapped["ChecklistItem"] = relationship()
