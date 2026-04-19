from __future__ import annotations
from typing import TYPE_CHECKING
import uuid
from sqlalchemy import String, ForeignKey, Enum, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .enums import TaskStatusEnum, OcrErrorCodeEnum
from .base import TimestampMixin, Base

if TYPE_CHECKING:
    from .nest import Nest
    from .analysis import File


class OcrTask(Base, TimestampMixin):
    """
    OCR 워커 비동기 태스크의 상태를 추적하는 모델입니다.

    Description:
        - Redis 큐에 작업을 발행할 때 PENDING으로 생성됩니다.
        - 이후 상태 업데이트(PROCESSING, SUCCESS, FAILED)는 OCR 워커에서 수행합니다.
        - 실패 시 error_code에 실패 원인이 기록됩니다.
    """

    __tablename__ = "ocr_task"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # 둥지 삭제 시 OCR 태스크도 함께 삭제
    nest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nest.id", ondelete="CASCADE")
    )
    # OCR 대상 파일. 파일 삭제 시 OCR 태스크도 함께 삭제
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("file.id", ondelete="CASCADE")
    )
    # Celery task 식별자. OCR 워커가 시작된 뒤 기록될 수 있으므로 nullable 유지
    celery_task_id: Mapped[str | None] = mapped_column(String(255))

    status: Mapped[TaskStatusEnum] = mapped_column(
        Enum(TaskStatusEnum, native_enum=False),
        default=TaskStatusEnum.PENDING,
    )
    error_code: Mapped[OcrErrorCodeEnum | None] = mapped_column(
        Enum(OcrErrorCodeEnum, native_enum=False)
    )
    # PROCESSING 전환 시 ocr-worker가 자신의 ID를 기록. beat의 워커 생존 확인에 사용
    worker_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    nest: Mapped["Nest"] = relationship(back_populates="ocr_tasks")
    file: Mapped["File"] = relationship(back_populates="ocr_tasks")
