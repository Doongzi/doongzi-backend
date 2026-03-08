import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.s3 import generate_presigned_url
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.schemas import IssuanceData, IssuanceStatusData
from app.domains.checklist.services.issuance_service import (
    request_issuance,
    get_issuance_status,
)
from app.models.enums import DocumentTypeEnum, TaskStatusEnum

router = APIRouter()


# ---------------------------------------------------------------------------
# 등기부등본 발급
# ---------------------------------------------------------------------------


@router.post(
    "/registry/issue",
    response_model=BaseResponse[IssuanceData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def issue_registry(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    # TODO: JWT 인증 구현 후 current_user = Depends(get_current_user) 로 교체
) -> BaseResponse[IssuanceData]:
    """
    등기부등본 자동 발급을 요청합니다.

    Input:
        nestId (UUID): path parameter — 발급 대상 둥지 ID

    Output:
        BaseResponse[IssuanceData]: 생성된 태스크 ID 및 PENDING 상태

    Exception:
        NestNotFoundException (404): 둥지를 찾을 수 없는 경우
        NestPermissionException (403): 해당 둥지에 대한 권한이 없는 경우

    Description:
        - 즉시 202를 응답하고, Celery 워커에서 비동기로 발급을 처리합니다.
        - 클라이언트는 반환된 task_id로 GET 엔드포인트를 폴링하여 상태를 확인합니다.
    """
    issuance_task = await request_issuance(
        db=db,
        nest_id=nestId,
        user_id=None,  # TODO: JWT 인증 구현 후 current_user.id 전달
        doc_type=DocumentTypeEnum.REGISTRY,
    )

    return BaseResponse(
        status=status.HTTP_202_ACCEPTED,
        message="Accepted",
        data=IssuanceData(
            task_id=str(issuance_task.id),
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
    # TODO: JWT 인증 구현 후 current_user = Depends(get_current_user) 로 교체
) -> BaseResponse[IssuanceStatusData]:
    """
    등기부등본 발급 태스크의 현재 상태를 조회합니다.

    Input:
        nestId (UUID): path parameter — 둥지 ID
        taskId (UUID): path parameter — IssuanceTask ID

    Output:
        BaseResponse[IssuanceStatusData]: 태스크 상태, 성공 시 file_url, 실패 시 error_code

    Exception:
        IssuanceTaskNotFoundException (404): 태스크를 찾을 수 없는 경우
        NestPermissionException (403): 해당 둥지에 대한 권한이 없는 경우

    Description:
        - FE 폴링 용도 엔드포인트입니다.
        - SUCCESS 시 S3 pre-signed URL을 생성하여 file_url에 담습니다.
    """
    issuance_task = await get_issuance_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=None,  # TODO: JWT 인증 구현 후 current_user.id 전달
    )

    file_url: str | None = None
    if issuance_task.status == TaskStatusEnum.SUCCESS and issuance_task.file_id:
        # file.s3_url(= s3 key)로 pre-signed URL 생성
        from app.models.analysis import File as FileModel

        file_record = await db.get(FileModel, issuance_task.file_id)
        if file_record:
            file_url = generate_presigned_url(file_record.s3_url)

    return BaseResponse(
        data=IssuanceStatusData(
            task_id=str(issuance_task.id),
            status=issuance_task.status,
            file_url=file_url,
            error_code=issuance_task.error_code,
        )
    )


# ---------------------------------------------------------------------------
# 건축물대장 발급
# ---------------------------------------------------------------------------


@router.post(
    "/ledger/issue",
    response_model=BaseResponse[IssuanceData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def issue_ledger(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    # TODO: JWT 인증 구현 후 current_user = Depends(get_current_user) 로 교체
) -> BaseResponse[IssuanceData]:
    """
    건축물대장 자동 발급을 요청합니다.

    Input:
        nestId (UUID): path parameter — 발급 대상 둥지 ID

    Output:
        BaseResponse[IssuanceData]: 생성된 태스크 ID 및 PENDING 상태

    Exception:
        NestNotFoundException (404): 둥지를 찾을 수 없는 경우
        NestPermissionException (403): 해당 둥지에 대한 권한이 없는 경우

    Description:
        - 즉시 202를 응답하고, Celery 워커에서 비동기로 발급을 처리합니다.
        - 클라이언트는 반환된 task_id로 GET 엔드포인트를 폴링하여 상태를 확인합니다.
    """
    issuance_task = await request_issuance(
        db=db,
        nest_id=nestId,
        user_id=None,  # TODO: JWT 인증 구현 후 current_user.id 전달
        doc_type=DocumentTypeEnum.LEDGER,
    )

    return BaseResponse(
        status=status.HTTP_202_ACCEPTED,
        message="Accepted",
        data=IssuanceData(
            task_id=str(issuance_task.id),
            status=issuance_task.status,
        ),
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
    # TODO: JWT 인증 구현 후 current_user = Depends(get_current_user) 로 교체
) -> BaseResponse[IssuanceStatusData]:
    """
    건축물대장 발급 태스크의 현재 상태를 조회합니다.

    Input:
        nestId (UUID): path parameter — 둥지 ID
        taskId (UUID): path parameter — IssuanceTask ID

    Output:
        BaseResponse[IssuanceStatusData]: 태스크 상태, 성공 시 file_url, 실패 시 error_code

    Exception:
        IssuanceTaskNotFoundException (404): 태스크를 찾을 수 없는 경우
        NestPermissionException (403): 해당 둥지에 대한 권한이 없는 경우

    Description:
        - FE 폴링 용도 엔드포인트입니다.
        - SUCCESS 시 S3 pre-signed URL을 생성하여 file_url에 담습니다.
    """
    issuance_task = await get_issuance_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=None,  # TODO: JWT 인증 구현 후 current_user.id 전달
    )

    file_url: str | None = None
    if issuance_task.status == TaskStatusEnum.SUCCESS and issuance_task.file_id:
        from app.models.analysis import File as FileModel

        file_record = await db.get(FileModel, issuance_task.file_id)
        if file_record:
            file_url = generate_presigned_url(file_record.s3_url)

    return BaseResponse(
        data=IssuanceStatusData(
            task_id=str(issuance_task.id),
            status=issuance_task.status,
            file_url=file_url,
            error_code=issuance_task.error_code,
        )
    )
