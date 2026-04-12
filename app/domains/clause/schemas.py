import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import ClauseStatusEnum, ClauseErrorCodeEnum, TaskStatusEnum


class ClauseAnalyzeRequest(BaseModel):
    """POST /nests/{nestId}/clauses/analyze 요청 스키마"""

    clauses: list[str]


class ClauseTaskData(BaseModel):
    """특약 분석 요청 응답 — task_id 목록 반환"""

    model_config = ConfigDict(from_attributes=True)

    task_id: uuid.UUID
    status: TaskStatusEnum


class ClauseAnalysisData(BaseModel):
    """분석 결과 스키마"""

    model_config = ConfigDict(from_attributes=True)

    status: ClauseStatusEnum
    category: str | None
    legal_basis: str | None
    explanation: str
    tenant_advice: str | None
    rag_sources: list
    model_used: str
    created_at: datetime


class ClauseTaskStatusData(BaseModel):
    """GET /nests/{nestId}/clauses/{taskId} 응답 스키마"""

    model_config = ConfigDict(from_attributes=True)

    task_id: uuid.UUID
    input_clause: str
    status: TaskStatusEnum
    error_code: ClauseErrorCodeEnum | None = None
    analysis: ClauseAnalysisData | None = None  # SUCCESS 시에만 채워짐
