from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Enum, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin
from .enums import ClauseStatusEnum, ClauseErrorCodeEnum, TaskStatusEnum

if TYPE_CHECKING:
    from .nest import Nest


class ClauseTask(Base, TimestampMixin):
    """
    독소조항 분석 Celery task 상태 추적 모델.

    Description:
        - 특약 문장 1개당 task 1개 생성 (PENDING)
        - clause-worker가 분석 완료 후 SUCCESS + ClauseAnalysis INSERT
        - 실패 시 FAILED + error_code 기록
    """

    __tablename__ = "clause_task"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    nest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nest.id", ondelete="CASCADE"),
        nullable=False,
    )
    input_clause: Mapped[str] = mapped_column(
        Text, nullable=False
    )  # 분석 요청한 특약 문장

    # chain의 batch_process_llm task id. 현재 코드에서 직접 읽지 않으나 Flower/로그 디버깅용으로 보존
    celery_task_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # clause-worker 인스턴스 식별자. WORKER_DEAD 판정에 사용
    worker_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 배치 내 순서. celery 결과(list[list[dict]])에서 몇 번째 인덱스인지 추적
    clause_index: Mapped[int] = mapped_column(default=0, nullable=False)

    status: Mapped[TaskStatusEnum] = mapped_column(
        Enum(TaskStatusEnum, native_enum=False),
        default=TaskStatusEnum.PENDING,
    )
    error_code: Mapped[ClauseErrorCodeEnum | None] = mapped_column(
        Enum(ClauseErrorCodeEnum, native_enum=False),
        nullable=True,
    )

    nest: Mapped["Nest"] = relationship(back_populates="clause_tasks")
    analysis: Mapped["ClauseAnalysis | None"] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class ClauseAnalysis(Base, TimestampMixin):
    """
    독소조항 분석 결과 모델. ClauseTask SUCCESS 시에만 생성.
    """

    __tablename__ = "clause_analysis"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clause_task.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    status: Mapped[ClauseStatusEnum] = mapped_column(
        Enum(ClauseStatusEnum, native_enum=False, length=30),
        nullable=False,
    )  # 판정 결과
    category: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # 독소조항 유형 (예: 임대인 일방적 계약해지)
    legal_basis: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # 판단 근거 법령 (예: 주택임대차보호법 제6조의3)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)  # LLM 판단 설명
    tenant_advice: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )  # 임차인 조언 (예: 삭제 요청하세요)
    rag_sources: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=list
    )  # 참조한 chunk 요약 (soft ref)
    model_used: Mapped[str] = mapped_column(Text, nullable=False)  # 사용한 LLM 모델명

    task: Mapped["ClauseTask"] = relationship(back_populates="analysis")
