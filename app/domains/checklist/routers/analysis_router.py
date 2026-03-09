import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.s3 import generate_presigned_url
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.schemas import IssuanceData, IssuanceStatusData
from app.domains.checklist.services.issuance_service import (
    get_issuance_status,
    request_issuance,
)
from app.models.enums import DocumentTypeEnum, TaskStatusEnum

router = APIRouter()


@router.post(
    "/registry/issue",
    response_model=BaseResponse[IssuanceData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def issue_registry(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    # TODO: replace with current_user = Depends(get_current_user)
) -> BaseResponse[IssuanceData]:
    issuance_task = await request_issuance(
        db=db,
        nest_id=nestId,
        user_id=None,  # TODO: use current_user.id after auth is wired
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
    # TODO: replace with current_user = Depends(get_current_user)
) -> BaseResponse[IssuanceStatusData]:
    issuance_task = await get_issuance_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=None,  # TODO: use current_user.id after auth is wired
        doc_type=DocumentTypeEnum.REGISTRY,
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


@router.post(
    "/ledger/issue",
    response_model=BaseResponse[IssuanceData],
    status_code=status.HTTP_202_ACCEPTED,
)
async def issue_ledger(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    # TODO: replace with current_user = Depends(get_current_user)
) -> BaseResponse[IssuanceData]:
    issuance_task = await request_issuance(
        db=db,
        nest_id=nestId,
        user_id=None,  # TODO: use current_user.id after auth is wired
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
    # TODO: replace with current_user = Depends(get_current_user)
) -> BaseResponse[IssuanceStatusData]:
    issuance_task = await get_issuance_status(
        db=db,
        nest_id=nestId,
        task_id=taskId,
        user_id=None,  # TODO: use current_user.id after auth is wired
        doc_type=DocumentTypeEnum.LEDGER,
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
