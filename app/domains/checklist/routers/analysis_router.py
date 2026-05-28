import uuid

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from redis.asyncio import Redis

from app.core.dependencies import get_current_user_uuid
from app.core.redis import get_cache_redis
from app.core.s3 import generate_presigned_url
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.exceptions import RegistryReissueNotReadyException
from app.domains.checklist.schemas import (
    IssuanceData,
    IssuanceStatusData,
    LLMReportData,
    LedgerAnalysisRequest,
    LedgerAnalysisReadinessData,
    ManualUploadCompleteData,
    ManualUploadCompleteRequest,
    ManualUploadPresignData,
    OcrStatusData,
    RegistryReissueData,
    RegistryReissueReadinessData,
    RegistryReissueManualUploadCompleteRequest,
    RegistryReissueManualUploadUrlRequest,
    RegistryReissueRequest,
    RegistryReissueStatusData,
    RegistryLlmAnalyzeRequest,
    RegistryLlmReadinessData,
)
from app.domains.checklist.services.issuance_service import (
    get_issuance_status,
    get_ocr_status,
    request_issuance,
)
from app.domains.checklist.services.ledger_analysis_service import (
    analyze_ledger,
    get_ledger_analysis_readiness,
)
from app.domains.checklist.services.llm_service import analyze_registry_with_llm
from app.domains.checklist.services.manual_upload_service import (
    complete_manual_upload,
    create_manual_upload_url,
)
from app.domains.checklist.services.reissue_service import (
    SOURCE_TARGET_ITEM_KEY_MAP,
    complete_registry_reissue_manual_upload,
    create_registry_reissue_manual_upload_url,
    get_registry_reissue_analysis_status,
    get_registry_reissue_readiness,
    get_registry_reissue_status,
    request_registry_reissue,
)
from app.domains.checklist.services.report_service import get_registry_llm_readiness
from app.models.analysis import File as FileModel
from app.models.enums import (
    DocumentTypeEnum,
    FileRoleEnum,
    IssuanceTriggeredByEnum,
    TaskStatusEnum,
)
from app.models.ocr import OcrTask

router = APIRouter()


@router.post(
    "/registry/issue",
    response_model=BaseResponse[IssuanceData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def issue_registry(
    nestId: uuid.UUID,
    force: bool = False,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[IssuanceData]:
    """
    Input:
        nestId (uuid.UUID): 등기부등본 발급 대상 둥지 ID
        force (bool): 이미 성공한 파일이 있어도 새로 발급하려는 명시적 요청인지 여부 (쿼리 파라미터).
            등기부등본은 캐시 재사용이 없으므로 동작 변화는 없지만, 두 문서 타입 간 API 대칭을 위해 허용합니다.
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
        force=force,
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
    "/registry/reissue/readiness",
    response_model=BaseResponse[RegistryReissueReadinessData],
    status_code=status.HTTP_200_OK,
)
async def get_registry_reissue_readiness_endpoint(
    nestId: uuid.UUID,
    sourceStatusId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[RegistryReissueReadinessData]:
    readiness = await get_registry_reissue_readiness(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        source_status_id=sourceStatusId,
    )
    return BaseResponse(data=readiness)


@router.post(
    "/registry/reissue",
    response_model=BaseResponse[RegistryReissueData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def reissue_registry(
    nestId: uuid.UUID,
    body: RegistryReissueRequest,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[RegistryReissueData]:
    issuance_task = await request_registry_reissue(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        source_status_id=body.source_status_id,
    )

    source_item_key = issuance_task.source_item_key
    if source_item_key is None or source_item_key not in SOURCE_TARGET_ITEM_KEY_MAP:
        raise RegistryReissueNotReadyException()

    return BaseResponse(
        status=status.HTTP_202_ACCEPTED,
        message="Accepted",
        data=RegistryReissueData(
            task_id=issuance_task.id,
            status=issuance_task.status,
            change_status=issuance_task.change_status,
            source_status_id=body.source_status_id,
            source_item_key=source_item_key,
            target_item_key=SOURCE_TARGET_ITEM_KEY_MAP[source_item_key],
        ),
    )


@router.post(
    "/registry/reissue/manual-upload-url",
    response_model=BaseResponse[ManualUploadPresignData],
    status_code=status.HTTP_201_CREATED,
)
async def create_registry_reissue_manual_upload_url_endpoint(
    nestId: uuid.UUID,
    body: RegistryReissueManualUploadUrlRequest,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ManualUploadPresignData]:
    upload_url, s3_key = await create_registry_reissue_manual_upload_url(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        source_status_id=body.source_status_id,
    )
    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=ManualUploadPresignData(upload_url=upload_url, s3_key=s3_key),
    )


@router.post(
    "/registry/reissue/manual-upload-complete",
    response_model=BaseResponse[RegistryReissueData],
    status_code=status.HTTP_201_CREATED,
)
async def complete_registry_reissue_manual_upload_endpoint(
    nestId: uuid.UUID,
    body: RegistryReissueManualUploadCompleteRequest,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[RegistryReissueData]:
    issuance_task = await complete_registry_reissue_manual_upload(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        source_status_id=body.source_status_id,
        s3_key=body.s3_key,
    )

    source_item_key = issuance_task.source_item_key
    if source_item_key is None or source_item_key not in SOURCE_TARGET_ITEM_KEY_MAP:
        raise RegistryReissueNotReadyException()

    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=RegistryReissueData(
            task_id=issuance_task.id,
            status=issuance_task.status,
            change_status=issuance_task.change_status,
            source_status_id=body.source_status_id,
            source_item_key=source_item_key,
            target_item_key=SOURCE_TARGET_ITEM_KEY_MAP[source_item_key],
        ),
    )


@router.get(
    "/registry/reissue/analysis",
    response_model=BaseResponse[RegistryReissueStatusData],
    status_code=status.HTTP_200_OK,
)
async def get_registry_reissue_analysis_status_endpoint(
    nestId: uuid.UUID,
    targetStatusId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[RegistryReissueStatusData]:
    issuance_task, ocr_task = await get_registry_reissue_analysis_status(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        target_status_id=targetStatusId,
    )

    file_url: str | None = None
    if issuance_task.status == TaskStatusEnum.SUCCESS and issuance_task.file_id:
        file_record = await db.get(FileModel, issuance_task.file_id)
        if file_record:
            file_url = generate_presigned_url(file_record.s3_url)

    target_item_key = None
    if issuance_task.source_item_key in SOURCE_TARGET_ITEM_KEY_MAP:
        target_item_key = SOURCE_TARGET_ITEM_KEY_MAP[issuance_task.source_item_key]

    return BaseResponse(
        data=RegistryReissueStatusData(
            task_id=issuance_task.id,
            issuance_status=issuance_task.status,
            file_url=file_url,
            error_code=issuance_task.error_code,
            ocr_task_id=ocr_task.id if ocr_task else None,
            ocr_status=ocr_task.status if ocr_task else None,
            ocr_error_code=ocr_task.error_code if ocr_task else None,
            change_status=issuance_task.change_status,
            previous_report_id=issuance_task.previous_report_id,
            source_status_id=issuance_task.source_status_id,
            source_item_key=issuance_task.source_item_key,
            target_item_key=target_item_key,
            issued_at=issuance_task.issued_at,
        )
    )


@router.get(
    "/registry/reissue/{taskId}",
    response_model=BaseResponse[RegistryReissueStatusData],
    status_code=status.HTTP_200_OK,
)
async def get_registry_reissue_status_endpoint(
    nestId: uuid.UUID,
    taskId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[RegistryReissueStatusData]:
    issuance_task, ocr_task = await get_registry_reissue_status(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        task_id=taskId,
    )

    file_url: str | None = None
    if issuance_task.status == TaskStatusEnum.SUCCESS and issuance_task.file_id:
        file_record = await db.get(FileModel, issuance_task.file_id)
        if file_record:
            file_url = generate_presigned_url(file_record.s3_url)

    target_item_key = None
    if issuance_task.source_item_key in SOURCE_TARGET_ITEM_KEY_MAP:
        target_item_key = SOURCE_TARGET_ITEM_KEY_MAP[issuance_task.source_item_key]

    return BaseResponse(
        data=RegistryReissueStatusData(
            task_id=issuance_task.id,
            issuance_status=issuance_task.status,
            file_url=file_url,
            error_code=issuance_task.error_code,
            ocr_task_id=ocr_task.id if ocr_task else None,
            ocr_status=ocr_task.status if ocr_task else None,
            ocr_error_code=ocr_task.error_code if ocr_task else None,
            change_status=issuance_task.change_status,
            previous_report_id=issuance_task.previous_report_id,
            source_status_id=issuance_task.source_status_id,
            source_item_key=issuance_task.source_item_key,
            target_item_key=target_item_key,
            issued_at=issuance_task.issued_at,
        )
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
        - 발급이 성공했고 file_id가 있더라도 사용자에게 노출된 task일 때만
          pre-signed URL과 OCR task_id를 함께 반환합니다.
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
    if (
        issuance_task.status == TaskStatusEnum.SUCCESS
        and issuance_task.file_id
        and issuance_task.visible_to_user_at is not None
    ):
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
    force: bool = False,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[IssuanceData]:
    """
    Input:
        nestId (uuid.UUID): 건축물대장 발급 대상 둥지 ID
        force (bool): 이미 성공한 파일이 있어도 새로 발급하려는 명시적 요청인지 여부 (쿼리 파라미터).
            True이면 기존 SUCCESS 태스크 재사용 로직을 건너뛰고 새 태스크를 생성합니다.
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
        force=force,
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
    body: RegistryLlmAnalyzeRequest | None = Body(default=None),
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
        LLMCooldownException(429): 같은 둥지의 동일 문서 유형에 대해 5분 안에 3회를 초과해 재요청한 경우
        LLMUserRateLimitException(429): 유저의 1시간 요청 횟수(10회) 초과 시

    Description:
        - 등기부등본 OCR 텍스트를 LLM에 전달하여 권리 분석 보고서를 생성합니다.
        - 생성된 보고서는 LLMReport 테이블에 저장됩니다.
    """
    report = await analyze_registry_with_llm(
        db=db,
        redis=redis,
        nest_id=nestId,
        user_id=user_id,
        reissue_task_id=body.reissue_task_id if body else None,
        source_status_id=body.source_status_id if body else None,
    )
    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=report,
    )


@router.get(
    "/registry/llm/readiness",
    response_model=BaseResponse[RegistryLlmReadinessData],
    status_code=status.HTTP_200_OK,
)
async def get_registry_llm_readiness_endpoint(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[RegistryLlmReadinessData]:
    """
    Input:
        nestId (uuid.UUID): 분석 준비 상태를 확인할 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[RegistryLlmReadinessData]: 최신 REGISTRY 파일과 OCR/리포트 상태

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - LLM 분석 가능 여부를 조회합니다.
        - 새 OCR 또는 LLM 분석 작업을 생성하지 않습니다.
    """
    readiness = await get_registry_llm_readiness(
        db=db,
        nest_id=nestId,
        user_id=user_id,
    )
    return BaseResponse(data=readiness)


@router.get(
    "/ledger/readiness",
    response_model=BaseResponse[LedgerAnalysisReadinessData],
    status_code=status.HTTP_200_OK,
)
async def get_ledger_analysis_readiness_endpoint(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[LedgerAnalysisReadinessData]:
    """
    Input:
        nestId (uuid.UUID): 분석 준비 상태를 확인할 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[LedgerAnalysisReadinessData]: 최신 PRIMARY LEDGER 파일과 파싱/리포트 상태

    Description:
        - 건축물대장 분석 가능 여부를 조회합니다.
        - 새 발급, 파싱, 분석 작업을 생성하지 않습니다.
    """
    readiness = await get_ledger_analysis_readiness(
        db=db,
        nest_id=nestId,
        user_id=user_id,
    )
    return BaseResponse(data=readiness)


@router.post(
    "/ledger",
    response_model=BaseResponse[LLMReportData],
    status_code=status.HTTP_201_CREATED,
)
async def analyze_ledger_endpoint(
    nestId: uuid.UUID,
    body: LedgerAnalysisRequest | None = Body(default=None),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[LLMReportData]:
    report = await analyze_ledger(
        db=db,
        redis=redis,
        nest_id=nestId,
        user_id=user_id,
        source_status_id=body.source_status_id if body else None,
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
        - 발급이 성공했고 file_id가 있더라도 사용자에게 노출된 task일 때만
          pre-signed URL을 함께 반환합니다.
    """
    issuance_task = await get_issuance_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.LEDGER,
    )

    file_url: str | None = None
    if (
        issuance_task.status == TaskStatusEnum.SUCCESS
        and issuance_task.file_id
        and issuance_task.visible_to_user_at is not None
    ):
        file_record = await db.get(FileModel, issuance_task.file_id)
        if file_record and file_record.file_role == FileRoleEnum.PRIMARY:
            file_url = generate_presigned_url(file_record.s3_url)

    return BaseResponse(
        data=IssuanceStatusData(
            task_id=issuance_task.id,
            status=issuance_task.status,
            file_url=file_url,
            error_code=issuance_task.error_code,
        )
    )


@router.post(
    "/registry/manual-upload-url",
    response_model=BaseResponse[ManualUploadPresignData],
    status_code=status.HTTP_201_CREATED,
)
async def create_registry_manual_upload_url(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ManualUploadPresignData]:
    """
    Input:
        nestId (uuid.UUID): 수동 업로드 대상 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[ManualUploadPresignData]: 등기부등본 업로드용 presigned PUT URL과 s3_key

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 자동/수동 발급 실패 시 사용자가 직접 받아온 PDF를 업로드하기 위한 presigned PUT URL을 발급합니다.
        - 클라이언트는 반환된 upload_url로 Content-Type: application/pdf 헤더와 함께 직접 PUT 업로드합니다.
    """
    upload_url, s3_key = await create_manual_upload_url(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.REGISTRY,
    )
    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=ManualUploadPresignData(upload_url=upload_url, s3_key=s3_key),
    )


@router.post(
    "/registry/manual-upload-complete",
    response_model=BaseResponse[ManualUploadCompleteData],
    status_code=status.HTTP_201_CREATED,
)
async def complete_registry_manual_upload(
    nestId: uuid.UUID,
    body: ManualUploadCompleteRequest,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ManualUploadCompleteData]:
    """
    Input:
        nestId (uuid.UUID): 수동 업로드 대상 둥지 ID
        body (ManualUploadCompleteRequest): s3_key를 포함한 완료 요청 본문
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[ManualUploadCompleteData]: 생성된 IssuanceTask ID와 상태(SUCCESS)

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        ManualUploadPathMismatchException(400): s3_key가 예상 prefix 밖
        ManualUploadFileTooLargeException(400): 파일 크기가 10MB 초과
        ManualUploadInvalidContentTypeException(400): Content-Type이 application/pdf가 아님
        ManualUploadInvalidPdfException(400): PDF 매직바이트 검증 실패

    Description:
        - presign으로 받은 s3_key를 다시 검증하고 S3에서 실제 업로드된 파일의 메타데이터/매직바이트를 확인합니다.
        - 검증 통과 시 File + IssuanceTask(MANUAL_UPLOAD, SUCCESS, visible) 레코드를
          한 트랜잭션으로 insert합니다.
    """
    issuance_task = await complete_manual_upload(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.REGISTRY,
        s3_key=body.s3_key,
    )
    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=ManualUploadCompleteData(
            issuance_task_id=issuance_task.id,
            status=issuance_task.status,
        ),
    )


@router.post(
    "/ledger/manual-upload-url",
    response_model=BaseResponse[ManualUploadPresignData],
    status_code=status.HTTP_201_CREATED,
)
async def create_ledger_manual_upload_url(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ManualUploadPresignData]:
    """
    Input:
        nestId (uuid.UUID): 수동 업로드 대상 둥지 ID
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[ManualUploadPresignData]: 건축물대장 업로드용 presigned PUT URL과 s3_key

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 자동/수동 발급 실패 시 사용자가 직접 받아온 건축물대장 PDF를 업로드하기 위한 presigned PUT URL을 발급합니다.
    """
    upload_url, s3_key = await create_manual_upload_url(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.LEDGER,
    )
    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=ManualUploadPresignData(upload_url=upload_url, s3_key=s3_key),
    )


@router.post(
    "/ledger/manual-upload-complete",
    response_model=BaseResponse[ManualUploadCompleteData],
    status_code=status.HTTP_201_CREATED,
)
async def complete_ledger_manual_upload(
    nestId: uuid.UUID,
    body: ManualUploadCompleteRequest,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ManualUploadCompleteData]:
    """
    Input:
        nestId (uuid.UUID): 수동 업로드 대상 둥지 ID
        body (ManualUploadCompleteRequest): s3_key를 포함한 완료 요청 본문
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[ManualUploadCompleteData]: 생성된 IssuanceTask ID와 상태(SUCCESS)

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        ManualUploadPathMismatchException(400): s3_key가 예상 prefix 밖
        ManualUploadFileTooLargeException(400): 파일 크기가 10MB 초과
        ManualUploadInvalidContentTypeException(400): Content-Type이 application/pdf가 아님
        ManualUploadInvalidPdfException(400): PDF 매직바이트 검증 실패

    Description:
        - presign으로 받은 s3_key를 다시 검증하고 S3에서 실제 업로드된 파일의 메타데이터/매직바이트를 확인합니다.
        - 검증 통과 시 File + IssuanceTask(MANUAL_UPLOAD, SUCCESS, visible) 레코드를
          한 트랜잭션으로 insert합니다.
    """
    issuance_task = await complete_manual_upload(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        doc_type=DocumentTypeEnum.LEDGER,
        s3_key=body.s3_key,
    )
    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=ManualUploadCompleteData(
            issuance_task_id=issuance_task.id,
            status=issuance_task.status,
        ),
    )
