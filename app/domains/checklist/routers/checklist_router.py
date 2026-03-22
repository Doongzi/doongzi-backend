import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.schemas import ChecklistStatusData
from app.domains.checklist.services.checklist_service import get_checklist_for_nest

router = APIRouter()


@router.get(
    "",
    response_model=BaseResponse[list[ChecklistStatusData]],
    status_code=status.HTTP_200_OK,
)
async def get_checklist(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[list[ChecklistStatusData]]:
    """
    Input:
        nestId (uuid.UUID): 체크리스트를 조회할 둥지 ID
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
    statuses = await get_checklist_for_nest(db=db, nest_id=nestId, user_id=user_id)
    data = [ChecklistStatusData.model_validate(s) for s in statuses]
    return BaseResponse(data=data)
