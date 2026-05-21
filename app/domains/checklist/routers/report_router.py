import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.exceptions import LLMReportNotFoundException
from app.domains.checklist.schemas import LLMReportData
from app.domains.checklist.services.report_service import (
    get_latest_ledger_report,
    get_latest_registry_llm_report,
    get_ledger_report,
    get_registry_llm_report,
)

router = APIRouter()


@router.get(
    "/registry-llm/latest",
    response_model=BaseResponse[LLMReportData | None],
    status_code=status.HTTP_200_OK,
)
async def get_latest_registry_llm_report_endpoint(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[LLMReportData | None]:
    """
    Input:
        nestId (uuid.UUID): 조회 대상 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[LLMReportData | None]: 최신 REGISTRY 파일 기준 최신 LLM 리포트, 없으면 data=null

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 리포트 재조회 전용 API입니다. 새 분석을 트리거하지 않습니다.
    """
    report = await get_latest_registry_llm_report(
        db=db,
        nest_id=nestId,
        user_id=user_id,
    )
    return BaseResponse(data=report)


@router.get(
    "/registry-llm/{reportId}",
    response_model=BaseResponse[LLMReportData],
    status_code=status.HTTP_200_OK,
)
async def get_registry_llm_report_endpoint(
    nestId: uuid.UUID,
    reportId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[LLMReportData]:
    """
    Input:
        nestId (uuid.UUID): 조회 대상 둥지 ID
        reportId (uuid.UUID): 조회할 LLMReport ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[LLMReportData]: 특정 LLM 분석 리포트

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        LLMReportNotFoundException(404): 대상 리포트가 없는 경우

    Description:
        - 특정 리포트 단건을 조회합니다. report의 nest_id가 경로의 nestId와 일치해야 합니다.
    """
    report = await get_registry_llm_report(
        db=db,
        nest_id=nestId,
        report_id=reportId,
        user_id=user_id,
    )
    if report is None:
        raise LLMReportNotFoundException()
    return BaseResponse(data=report)


@router.get(
    "/ledger/latest",
    response_model=BaseResponse[LLMReportData | None],
    status_code=status.HTTP_200_OK,
)
async def get_latest_ledger_report_endpoint(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[LLMReportData | None]:
    report = await get_latest_ledger_report(
        db=db,
        nest_id=nestId,
        user_id=user_id,
    )
    return BaseResponse(data=report)


@router.get(
    "/ledger/{reportId}",
    response_model=BaseResponse[LLMReportData],
    status_code=status.HTTP_200_OK,
)
async def get_ledger_report_endpoint(
    nestId: uuid.UUID,
    reportId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[LLMReportData]:
    report = await get_ledger_report(
        db=db,
        nest_id=nestId,
        report_id=reportId,
        user_id=user_id,
    )
    if report is None:
        raise LLMReportNotFoundException()
    return BaseResponse(data=report)
