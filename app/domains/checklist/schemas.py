import uuid

from pydantic import BaseModel

from app.models.enums import TaskStatusEnum


class IssuanceData(BaseModel):
    """
    발급 요청 생성 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/issue 응답에 사용합니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum


class IssuanceStatusData(BaseModel):
    """
    발급 상태 조회 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/analysis/{docType}/issue/{taskId} 응답에 사용합니다.
        - SUCCESS 시 file_url이 채워집니다.
        - FAILED 시 error_code가 채워집니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum
    file_url: str | None = None
    error_code: str | None = None
