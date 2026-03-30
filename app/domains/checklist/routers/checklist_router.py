import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.schemas import (
    ChecklistProgressData,
    ChecklistStatusData,
    ChecklistToggleData,
    ChecklistToggleItem,
    ChecklistToggleRequest,
)
from app.domains.checklist.services.checklist_service import get_checklist_for_nest
from app.domains.checklist.services.checklist_service import (
    get_checklist_progress as get_checklist_progress_service,
)
from app.domains.checklist.services.checklist_service import (
    toggle_checklist_item as toggle_checklist_item_service,
)
from app.models.enums import StageEnum

router = APIRouter()


@router.get(
    "",
    response_model=BaseResponse[list[ChecklistStatusData]],
    status_code=status.HTTP_200_OK,
)
async def get_checklist(
    nestId: uuid.UUID,
    stage: StageEnum | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[list[ChecklistStatusData]]:
    """
    Input:
        nestId (uuid.UUID): 체크리스트를 조회할 둥지 ID
        stage (StageEnum | None): 체크리스트 항목의 stage 필터 (선택적, 쿼리 파라미터)
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[list[ChecklistStatusData]]: 체크리스트 항목 및 진행 상황 목록

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 해당 둥지가 존재하지 않는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        인증된 사용자가 소유한 둥지의 체크리스트 항목과 진행 상황을 조회합니다.
    """
    statuses = await get_checklist_for_nest(
        db=db, nest_id=nestId, user_id=user_id, stage=stage
    )
    data = [ChecklistStatusData.model_validate(s) for s in statuses]
    return BaseResponse(data=data)


@router.get(
    "/progress",
    response_model=BaseResponse[ChecklistProgressData],
    status_code=status.HTTP_200_OK,
)
async def get_checklist_progress(
    nestId: uuid.UUID,
    stage: StageEnum | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ChecklistProgressData]:
    """
    Input:
        nestId (uuid.UUID): 진행률을 조회할 둥지 ID
        stage (StageEnum | None): 집계 대상 단계 필터 (선택적, 쿼리 파라미터)
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[ChecklistProgressData]: 전체 진행률 및 단계별 진행률

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 해당 둥지가 존재하지 않는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        인증된 사용자가 소유한 둥지의 체크리스트 진행률을 단계별로 집계하여 반환합니다.
        stage 파라미터가 있으면 해당 단계만, 없으면 전체 단계(PRE → CONTRACT → POST)를 집계합니다.
    """
    progress = await get_checklist_progress_service(
        db=db, nest_id=nestId, user_id=user_id, stage=stage
    )
    return BaseResponse(data=progress)


@router.patch(
    "/{statusId}",
    response_model=BaseResponse[ChecklistToggleData],
    status_code=status.HTTP_200_OK,
)
async def toggle_checklist(
    nestId: uuid.UUID,
    statusId: uuid.UUID,
    payload: ChecklistToggleRequest,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ChecklistToggleData]:
    """
    Input:
        nestId (uuid.UUID): 체크리스트 항목이 속한 둥지 ID (경로 파라미터)
        statusId (uuid.UUID): 토글할 ChecklistStatus ID (경로 파라미터)
        payload (ChecklistToggleRequest): 변경할 체크 여부
        db (AsyncSession): 비동기 데이터베이스 세션
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[ChecklistToggleData]: 변경된 항목 목록 (부모/자식 cascade 포함)

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 해당 둥지가 존재하지 않는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        ChecklistStatusNotFoundException(404): 해당 status_id의 ChecklistStatus가 없는 경우

    Description:
        인증된 사용자가 소유한 둥지의 특정 체크리스트 항목의 완료 여부를 토글합니다.
        부모 항목 토글 시 자식 전체에, 자식 항목 토글 시 부모에 cascade가 적용됩니다.
    """
    changed = await toggle_checklist_item_service(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        status_id=statusId,
        is_checked=payload.is_checked,
    )
    return BaseResponse(
        data=ChecklistToggleData(
            updated=[ChecklistToggleItem(item_id=i, is_checked=c) for i, c in changed]
        )
    )
