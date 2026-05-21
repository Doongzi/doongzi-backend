import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    DocumentTypeEnum,
    IssuanceErrorCodeEnum,
    NotificationReferenceTypeEnum,
    RegistryChangeStatusEnum,
    TaskStatusEnum,
)


class NotificationIssuanceData(BaseModel):
    """알림이 참조하는 발급 작업의 요약 정보."""

    task_id: uuid.UUID
    document_type: DocumentTypeEnum
    status: TaskStatusEnum
    error_code: IssuanceErrorCodeEnum | None
    source_status_id: uuid.UUID | None
    source_item_key: str | None
    change_status: RegistryChangeStatusEnum | None


class NotificationData(BaseModel):
    """알림 단건 응답 스키마."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    nest_id: uuid.UUID | None
    reference_type: NotificationReferenceTypeEnum | None
    reference_id: uuid.UUID | None
    title: str
    message: str
    is_read: bool
    created_at: datetime
    issuance: NotificationIssuanceData | None = None


class NotificationListData(BaseModel):
    """알림 목록 응답 스키마."""

    model_config = ConfigDict(from_attributes=True)

    notifications: list[NotificationData]
    total: int
    page: int
    size: int


class UnreadCountData(BaseModel):
    """안 읽은 알림 수 응답 스키마."""

    model_config = ConfigDict(from_attributes=True)

    count: int


class StreamTicketData(BaseModel):
    """SSE 연결 전 발급받는 stream ticket 응답 스키마."""

    ticket: str = Field(
        description="`/notifications/stream-ticket`으로 발급받고 TTL 동안 사용할 수 있는 stream ticket",
    )
