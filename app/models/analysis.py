from sqlalchemy import Column, String, ForeignKey, Text, Enum
from sqlalchemy.dialects.postgresql import UUID, JSONB
import uuid
from .enums import DocumentTypeEnum
from .base import TimestampMixin, Base


class File(Base, TimestampMixin):
    __tablename__ = "file"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # 둥지가 삭제되어도 파일은 남아야 하므로 SET_NULL로 설정
    nest_id = Column(
        UUID(as_uuid=True), ForeignKey("nest.id", on_delete="SET_NULL"), nullable=True
    )

    document_type = Column(Enum(DocumentTypeEnum, native_enum=False), nullable=False)
    s3_url = Column(String(255), nullable=False)
    ocr_text = Column(JSONB, nullable=True)


class LLMReport(Base, TimestampMixin):
    __tablename__ = "llm_report"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # 둥지가 삭제되어도 AI 학습용으로 사용하기 위해 SET_NULL로 설정
    nest_id = Column(
        UUID(as_uuid=True), ForeignKey("nest.id", on_delete="SET_NULL"), nullable=True
    )
    # 파일이 삭제되어도 보고서는 남아야 하므로 SET_NULL로 설정
    file_id = Column(
        UUID(as_uuid=True), ForeignKey("file.id", on_delete="SET_NULL"), nullable=True
    )

    input_snapshot = Column(JSONB, nullable=False)
    output_report = Column(JSONB, nullable=False)
    summary = Column(Text, nullable=True)
    ai_model = Column(String(50), nullable=False)
