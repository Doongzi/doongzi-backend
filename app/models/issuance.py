from __future__ import annotations
from typing import TYPE_CHECKING
from datetime import datetime
import uuid
from sqlalchemy import DateTime, String, ForeignKey, Enum, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .enums import (
    DocumentTypeEnum,
    TaskStatusEnum,
    IssuanceErrorCodeEnum,
    IssuanceTriggeredByEnum,
    RegistryChangeStatusEnum,
)
from .base import TimestampMixin, Base

if TYPE_CHECKING:
    from .nest import Nest
    from .analysis import File, LLMReport


class IssuanceTask(Base, TimestampMixin):
    """
    등기부등본/건축물대장의 **파일 획득 이력**을 기록하는 모델입니다.

    Description:
        - triggered_by로 파일이 어떤 경로로 들어왔는지 구분합니다:
          AUTO(둥지 생성 시 자동 발급) / MANUAL(사용자 요청 재발급) / MANUAL_UPLOAD(사용자 PDF 직접 업로드).
        - AUTO·MANUAL: Celery 태스크가 PENDING으로 생성되고 완료/실패 시 상태 전이.
        - MANUAL_UPLOAD: 사용자 업로드 검증 완료 시 SUCCESS + file_id로 바로 insert (celery_task_id/error_code는 NULL).
        - visible_to_user_at으로 발급 출처와 별개인 사용자 UI 노출 가능 여부를 판단합니다.
        - 성공 시 file_id에 획득된 파일 레코드가 연결됩니다.
        - 실패 시 error_code에 실패 원인이 기록됩니다 (AUTO·MANUAL 전용).
    """

    __tablename__ = "issuance_task"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # 둥지 삭제 시 발급 태스크도 함께 삭제
    nest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nest.id", ondelete="CASCADE")
    )
    # Celery 태스크 dispatch 후 저장 (dispatch 전에는 None)
    celery_task_id: Mapped[str | None] = mapped_column(String(255))

    status: Mapped[TaskStatusEnum] = mapped_column(
        Enum(TaskStatusEnum, native_enum=False),
        default=TaskStatusEnum.PENDING,
    )
    document_type: Mapped[DocumentTypeEnum] = mapped_column(
        Enum(DocumentTypeEnum, native_enum=False)
    )
    # 발급 완료 시 생성된 File 레코드 연결. File 삭제 시 참조만 해제 (SET NULL)
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="SET NULL")
    )
    previous_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("file.id", ondelete="SET NULL"),
        nullable=True,
    )
    previous_report_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llm_report.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_status_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("checklist_status.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_item_key: Mapped[str | None] = mapped_column(String(50), nullable=True)
    error_code: Mapped[IssuanceErrorCodeEnum | None] = mapped_column(
        Enum(IssuanceErrorCodeEnum, native_enum=False)
    )
    # PROCESSING 전환 시 issuance-worker가 자신의 ID를 기록. beat의 Celery 워커 생존 확인에 사용
    worker_id: Mapped[str | None] = mapped_column(String, nullable=True)
    # 자동 발급(둥지 생성 시) vs 수동 발급(사용자 요청)
    # 파일 획득 경로: AUTO=자동 발급, MANUAL=사용자 요청 발급, MANUAL_UPLOAD=사용자 PDF 직접 업로드
    triggered_by: Mapped[IssuanceTriggeredByEnum] = mapped_column(
        Enum(IssuanceTriggeredByEnum, native_enum=False, length=20),
        default=IssuanceTriggeredByEnum.AUTO,
        server_default="AUTO",
    )
    # 사용자가 명시적으로 발급 결과를 보려고 한 시점
    visible_to_user_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    issued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    change_status: Mapped[RegistryChangeStatusEnum | None] = mapped_column(
        Enum(RegistryChangeStatusEnum, native_enum=False, length=20),
        nullable=True,
    )
    change_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    nest: Mapped["Nest"] = relationship(back_populates="issuance_tasks")
    file: Mapped["File | None"] = relationship(
        back_populates="issuance_tasks",
        foreign_keys=[file_id],
    )
    previous_file: Mapped["File | None"] = relationship(
        foreign_keys=[previous_file_id],
    )
    previous_report: Mapped["LLMReport | None"] = relationship(
        foreign_keys=[previous_report_id],
    )
