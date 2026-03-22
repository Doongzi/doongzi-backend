import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domains.checklist.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)
from app.models.checklist import ChecklistStatus
from app.models.nest import Nest


async def get_checklist_for_nest(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[ChecklistStatus]:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 체크리스트를 조회할 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID

    Output:
        list[ChecklistStatus]: 해당 둥지의 ChecklistStatus 목록 (item 관계 포함)

    Exception:
        NestNotFoundException(404): 해당 nest_id의 둥지가 존재하지 않을 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닐 경우

    Description:
        둥지 존재 여부와 소유 권한을 검증한 뒤,
        해당 둥지의 모든 ChecklistStatus를 item 정보와 함께 반환합니다.
    """
    nest = await db.scalar(select(Nest).where(Nest.id == nest_id))
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    statuses = (
        await db.scalars(
            select(ChecklistStatus)
            .where(ChecklistStatus.nest_id == nest_id)
            .options(selectinload(ChecklistStatus.item))
            .order_by(ChecklistStatus.item_id)
        )
    ).all()
    return list(statuses)
