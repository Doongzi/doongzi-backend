from __future__ import annotations
from typing import TYPE_CHECKING, Any
import uuid
from sqlalchemy import String, ForeignKey, Enum, text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .enums import DocumentTypeEnum, FileRoleEnum, LedgerTypeEnum
from .base import TimestampMixin, Base

# Nest 모델과의 순환 참조를 방지하기 위한 설정
if TYPE_CHECKING:
    from .nest import Nest
    from .issuance import IssuanceTask
    from .ocr import OcrTask


class File(Base, TimestampMixin):
    __tablename__ = "file"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # 둥지가 삭제되어도 파일은 남아야 하므로 SET_NULL로 설정
    nest_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("nest.id", ondelete="SET NULL")
    )

    document_type: Mapped[DocumentTypeEnum] = mapped_column(
        Enum(DocumentTypeEnum, native_enum=False)
    )
    ledger_type: Mapped[LedgerTypeEnum | None] = mapped_column(
        Enum(LedgerTypeEnum, native_enum=False, length=20),
        nullable=True,
    )
    file_role: Mapped[FileRoleEnum] = mapped_column(
        Enum(FileRoleEnum, native_enum=False, length=20),
        default=FileRoleEnum.PRIMARY,
        server_default=FileRoleEnum.PRIMARY.value,
        nullable=False,
    )
    s3_url: Mapped[str | None] = mapped_column(String(255))
    ocr_text: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # 특정 파일에 속한 둥지 정보와 AI 보고서 정보 (양방향)
    nest: Mapped["Nest | None"] = relationship(back_populates="files")
    issuance_tasks: Mapped[list["IssuanceTask"]] = relationship(
        back_populates="file",
        foreign_keys="IssuanceTask.file_id",
    )
    ocr_tasks: Mapped[list["OcrTask"]] = relationship(back_populates="file")
    reports: Mapped[list["LLMReport"]] = relationship(
        back_populates="file", cascade="all, delete-orphan"
    )


class LLMReport(Base, TimestampMixin):
    __tablename__ = "llm_report"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # AI 학습용으로 유지하기 위해 SET NULL
    nest_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("nest.id", ondelete="SET NULL")
    )
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="SET NULL")
    )

    output_report: Mapped[dict[str, Any]] = mapped_column(JSONB)
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ai_model: Mapped[str] = mapped_column(String(50))

    # 특정 보고서에 속한 둥지 정보와 파일 정보 (양방향)
    nest: Mapped["Nest | None"] = relationship(back_populates="reports")
    file: Mapped["File | None"] = relationship(back_populates="reports")
