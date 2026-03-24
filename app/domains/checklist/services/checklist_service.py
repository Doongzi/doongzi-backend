import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domains.nest.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)
from app.domains.checklist.exceptions import ChecklistStatusNotFoundException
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


async def toggle_checklist_item(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    item_id: int,
    is_checked: bool,
) -> tuple[int, bool]:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 체크리스트 항목이 속한 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID
        item_id (int): 토글할 체크리스트 항목 ID (checklist_item.id)
        is_checked (bool): 변경할 체크 여부

    Output:
        tuple[int, bool]: (item_id, is_checked) — 업데이트된 항목 ID와 체크 여부

    Exception:
        NestNotFoundException(404): 해당 nest_id의 둥지가 존재하지 않을 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닐 경우
        ChecklistStatusNotFoundException(404): 해당 둥지에 item_id에 해당하는 항목이 없을 경우

    Description:
        둥지 존재 여부와 소유 권한을 검증한 뒤,
        nest_id + item_id 조합으로 ChecklistStatus를 조회하여 is_checked를 업데이트합니다.
    """
    nest = await db.scalar(select(Nest).where(Nest.id == nest_id))
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    checklist_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.nest_id == nest_id,
            ChecklistStatus.item_id == item_id,
        )
    )
    if checklist_status is None:
        raise ChecklistStatusNotFoundException()

    checklist_status.is_checked = is_checked
    await db.commit()

    return item_id, is_checked
