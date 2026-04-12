import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from redis.asyncio import Redis

from app.core.dependencies import get_current_user_uuid
from app.core.redis import get_cache_redis
from app.core.s3 import generate_presigned_url
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.schemas import (
    IssuanceData,
    IssuanceStatusData,
    LLMReportData,
    OcrStatusData,
)
from app.domains.checklist.services.issuance_service import (
    get_issuance_status,
    get_ocr_status,
    request_issuance,
)
from app.domains.checklist.services.llm_service import analyze_registry_with_llm
from app.models.analysis import File as FileModel
from app.models.enums import DocumentTypeEnum, IssuanceTriggeredByEnum, TaskStatusEnum
from app.models.ocr import OcrTask

router = APIRouter()


@router.post(
    "/registry/issue",
    response_model=BaseResponse[IssuanceData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def issue_registry(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[IssuanceData]:
    """
    Input:
        nestId (uuid.UUID): 등기부등본 발급 대상 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[IssuanceData]: 발급 태스크 ID와 현재 상태를 담은 응답

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 등기부등본 자동 발급 태스크를 생성하거나, 이미 진행 중인 활성 태스크를 재사용합니다.
        - 비동기 발급은 Celery 태스크로 위임하고, 클라이언트는 반환된 task_id로 상태를 조회합니다.
    """
    issuance_task = await request_issuance(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.REGISTRY,
        triggered_by=IssuanceTriggeredByEnum.MANUAL,
    )

    return BaseResponse(
        status=status.HTTP_202_ACCEPTED,
        message="Accepted",
        data=IssuanceData(
            task_id=issuance_task.id,
            status=issuance_task.status,
        ),
    )


@router.get(
    "/registry/issue/{taskId}",
    response_model=BaseResponse[IssuanceStatusData],
    status_code=status.HTTP_200_OK,
)
async def get_registry_issue_status(
    nestId: uuid.UUID,
    taskId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[IssuanceStatusData]:
    """
    Input:
        nestId (uuid.UUID): 발급 대상 둥지 ID
        taskId (uuid.UUID): 조회할 등기부등본 발급 태스크 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[IssuanceStatusData]: 발급 상태, 파일 URL, 에러 코드를 담은 응답

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        IssuanceTaskNotFoundException(404): task_id가 없거나 문서 타입이 맞지 않는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 등기부등본 발급 태스크의 현재 상태를 조회합니다.
        - 발급이 성공했고 file_id가 있으면 pre-signed URL을 생성해 함께 반환합니다.
    """
    issuance_task = await get_issuance_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.REGISTRY,
    )

    file_url: str | None = None
    ocr_task_id: uuid.UUID | None = None
    if issuance_task.status == TaskStatusEnum.SUCCESS and issuance_task.file_id:
        file_record = await db.get(FileModel, issuance_task.file_id)
        if file_record:
            file_url = generate_presigned_url(file_record.s3_url)

        ocr_result = await db.execute(
            select(OcrTask).where(OcrTask.file_id == issuance_task.file_id)
        )
        ocr_task = ocr_result.scalar_one_or_none()
        if ocr_task:
            ocr_task_id = ocr_task.id

    return BaseResponse(
        data=IssuanceStatusData(
            task_id=issuance_task.id,
            status=issuance_task.status,
            file_url=file_url,
            error_code=issuance_task.error_code,
            ocr_task_id=ocr_task_id,
        )
    )


@router.post(
    "/ledger/issue",
    response_model=BaseResponse[IssuanceData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def issue_ledger(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[IssuanceData]:
    """
    Input:
        nestId (uuid.UUID): 건축물대장 발급 대상 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[IssuanceData]: 발급 태스크 ID와 현재 상태를 담은 응답

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 건축물대장 자동 발급 태스크를 생성하거나, 이미 진행 중인 활성 태스크를 재사용합니다.
        - 비동기 발급은 Celery 태스크로 위임하고, 클라이언트는 반환된 task_id로 상태를 조회합니다.
    """
    issuance_task = await request_issuance(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.LEDGER,
        triggered_by=IssuanceTriggeredByEnum.MANUAL,
    )

    return BaseResponse(
        status=status.HTTP_202_ACCEPTED,
        message="Accepted",
        data=IssuanceData(
            task_id=issuance_task.id,
            status=issuance_task.status,
        ),
    )


@router.get(
    "/registry/ocr/{taskId}",
    response_model=BaseResponse[OcrStatusData],
    status_code=status.HTTP_200_OK,
)
async def get_registry_ocr_status(
    nestId: uuid.UUID,
    taskId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[OcrStatusData]:
    """
    Input:
        nestId (uuid.UUID): 조회 대상 둥지 ID
        taskId (uuid.UUID): 조회할 OCR 태스크 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[OcrStatusData]: OCR 태스크 ID, 상태, 에러 코드를 담은 응답

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        OcrTaskNotFoundException(404): task_id가 없거나 nest_id와 일치하지 않는 경우
        NestNotFoundException(404): 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 등기부등본 OCR 태스크의 현재 상태를 조회합니다.
    """
    ocr_task = await get_ocr_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=user_id,
    )

    return BaseResponse(
        data=OcrStatusData(
            task_id=ocr_task.id,
            status=ocr_task.status,
            error_code=ocr_task.error_code,
        )
    )


@router.post(
    "/registry/llm",
    response_model=BaseResponse[LLMReportData],
    status_code=status.HTTP_201_CREATED,
)
async def analyze_registry_llm(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[LLMReportData]:
    """
    Input:
        nestId (uuid.UUID): LLM 분석 대상 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        redis (Redis): 비동기 Redis 클라이언트
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[LLMReportData]: 생성된 LLM 분석 보고서

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        FileNotFoundException(404): 해당 둥지의 등기부등본 파일이 없는 경우
        OcrNotReadyException(400): OCR 결과가 아직 준비되지 않은 경우
        LLMCooldownException(429): 같은 둥지의 동일 문서 유형에 대해 5분 이내 재요청한 경우
        LLMUserRateLimitException(429): 유저의 1시간 요청 횟수(10회) 초과 시

    Description:
        - 등기부등본 OCR 텍스트를 LLM에 전달하여 권리 분석 보고서를 생성합니다.
        - 생성된 보고서는 LLMReport 테이블에 저장됩니다.
    """
    report = await analyze_registry_with_llm(
        db=db, redis=redis, nest_id=nestId, user_id=user_id
    )
    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=report,
    )


@router.get(
    "/ledger/issue/{taskId}",
    response_model=BaseResponse[IssuanceStatusData],
    status_code=status.HTTP_200_OK,
)
async def get_ledger_issue_status(
    nestId: uuid.UUID,
    taskId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[IssuanceStatusData]:
    """
    Input:
        nestId (uuid.UUID): 발급 대상 둥지 ID
        taskId (uuid.UUID): 조회할 건축물대장 발급 태스크 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[IssuanceStatusData]: 발급 상태, 파일 URL, 에러 코드를 담은 응답

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        IssuanceTaskNotFoundException(404): task_id가 없거나 문서 타입이 맞지 않는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 건축물대장 발급 태스크의 현재 상태를 조회합니다.
        - 발급이 성공했고 file_id가 있으면 pre-signed URL을 생성해 함께 반환합니다.
    """
    issuance_task = await get_issuance_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.LEDGER,
    )

    file_url: str | None = None
    if issuance_task.status == TaskStatusEnum.SUCCESS and issuance_task.file_id:
        file_record = await db.get(FileModel, issuance_task.file_id)
        if file_record:
            file_url = generate_presigned_url(file_record.s3_url)

    return BaseResponse(
        data=IssuanceStatusData(
            task_id=issuance_task.id,
            status=issuance_task.status,
            file_url=file_url,
            error_code=issuance_task.error_code,
        )
    )
