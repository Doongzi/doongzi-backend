import uuid
from datetime import datetime
from typing import Any

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    ChecklistStatusEnum,
    StageEnum,
    TaskStatusEnum,
)


class ManualUploadPresignData(BaseModel):
    """
    수동 업로드용 presigned PUT URL 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/manual-upload-url 응답에 사용합니다.
        - 클라이언트는 upload_url로 PDF를 PUT한 뒤 s3_key를 complete 호출에 전달합니다.
    """

    upload_url: str = Field(..., description="S3 presigned PUT URL (10분 유효)")
    s3_key: str = Field(..., description="업로드 대상 S3 오브젝트 키")


class ManualUploadCompleteRequest(BaseModel):
    """
    수동 업로드 완료 요청 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/manual-upload-complete 요청에 사용합니다.
    """

    s3_key: str = Field(
        ..., max_length=500, description="presign 단계에서 발급받은 S3 오브젝트 키"
    )


class ManualUploadCompleteData(BaseModel):
    """
    수동 업로드 완료 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/manual-upload-complete 응답에 사용합니다.
        - 최신 파일 URL 등은 포함하지 않으며, 클라이언트는 이후 nest 재조회로 최신 상태를 얻습니다.
    """

    issuance_task_id: uuid.UUID
    status: TaskStatusEnum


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
        - SUCCESS 시 file_url, ocr_task_id가 채워집니다.
        - FAILED 시 error_code가 채워집니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum
    file_url: str | None = None
    error_code: str | None = None
    ocr_task_id: uuid.UUID | None = None


class OcrStatusData(BaseModel):
    """
    OCR 상태 조회 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/analysis/registry/ocr/{taskId} 응답에 사용합니다.
        - FAILED 시 error_code가 채워집니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum
    error_code: str | None = None


class LLMReportData(BaseModel):
    """
    LLM 분석 보고서 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/registry/llm 응답에 사용합니다.
    """

    id: uuid.UUID
    nest_id: uuid.UUID | None
    file_id: uuid.UUID | None
    output_report: dict[str, Any]
    summary: dict[str, Any] | None
    ai_model: str
    created_at: datetime


class ChecklistStatusData(BaseModel):
    """
    체크리스트 진행 상황 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/checklist 응답에 사용합니다.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(..., description="체크리스트 상태 ID")
    item_key: str = Field(..., description="팩토리 파이프라인 기반 항목 키")
    status: ChecklistStatusEnum = Field(
        ..., description="진행 상태 (LOCKED/TODO/SUCCESS)"
    )


class ChecklistToggleRequest(BaseModel):
    """
    체크리스트 항목 토글 요청 스키마입니다.

    Description:
        - PATCH /nests/{nestId}/checklist/{statusId} 요청에 사용합니다.
        - TODO ↔ SUCCESS 전환만 허용합니다. LOCKED 상태는 직접 지정할 수 없습니다.
    """

    status: Literal[ChecklistStatusEnum.TODO, ChecklistStatusEnum.SUCCESS] = Field(
        ...,
        description="변경할 진행 상태 (TODO 또는 SUCCESS만 허용, LOCKED 직접 지정 불가)",
    )


class ChecklistToggleItem(BaseModel):
    """
    토글로 인해 변경된 단일 항목 스키마입니다.
    """

    status_id: uuid.UUID = Field(..., description="ChecklistStatus ID")
    status: ChecklistStatusEnum = Field(..., description="변경된 진행 상태")


class ChecklistToggleData(BaseModel):
    """
    체크리스트 항목 토글 응답 스키마입니다.

    Description:
        - PATCH /nests/{nestId}/checklist/{statusId} 응답에 사용합니다.
    """

    updated: list[ChecklistToggleItem] = Field(..., description="변경된 항목 목록")


class StageProgressData(BaseModel):
    """
    단계별 진행률 스키마입니다.

    Description:
        - GET /nests/{nestId}/checklist/progress 응답의 by_stage 배열 요소에 사용합니다.
    """

    stage: StageEnum = Field(..., description="단계 (PRE/CONTRACT/POST)")
    total: int = Field(..., description="해당 단계 전체 항목 수")
    checked: int = Field(..., description="해당 단계 완료 항목 수")
    progress_percent: int = Field(..., description="해당 단계 진행률 (0~100)")


class ChecklistProgressData(BaseModel):
    """
    진행률 대시보드 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/checklist/progress 응답에 사용합니다.
        - stage 쿼리 파라미터가 없으면 전체 단계 집계, 있으면 해당 단계만 집계합니다.
    """

    total: int = Field(..., description="전체 항목 수")
    checked: int = Field(..., description="완료 항목 수")
    progress_percent: int = Field(..., description="전체 진행률 (0~100)")
    by_stage: list[StageProgressData] = Field(..., description="단계별 진행률")
