import uuid

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domains.nest.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)
from app.domains.checklist.exceptions import ChecklistStatusNotFoundException
from app.domains.checklist.schemas import ChecklistProgressData, StageProgressData
from app.models.checklist import ChecklistItem, ChecklistStatus
from app.models.enums import StageEnum
from app.models.nest import Nest


async def get_checklist_for_nest(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    stage: StageEnum | None = None,
) -> list[ChecklistStatus]:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 체크리스트를 조회할 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID
        stage (StageEnum | None): 체크리스트 항목의 stage 필터 (선택적)

    Output:
        list[ChecklistStatus]: 해당 둥지의 ChecklistStatus 목록 (item 관계 포함)

    Exception:
        NestNotFoundException(404): 해당 nest_id의 둥지가 존재하지 않을 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닐 경우

    Description:
        둥지 존재 여부와 소유 권한을 검증한 뒤,
        해당 둥지의 모든 ChecklistStatus를 item 정보와 함께 반환합니다.
        stage 필터가 제공된 경우, 해당 stage에 속하는 ChecklistItem의 ChecklistStatus만 반환합니다.
    """

    nest = await db.scalar(select(Nest).where(Nest.id == nest_id))
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    stmt = (
        select(ChecklistStatus)
        .where(ChecklistStatus.nest_id == nest_id)
        .options(selectinload(ChecklistStatus.item))
        .order_by(ChecklistStatus.item_id)
    )

    if stage is not None:
        stmt = stmt.join(ChecklistItem, ChecklistStatus.item_id == ChecklistItem.id)
        stmt = stmt.where(ChecklistItem.stage == stage)

    statuses = (await db.scalars(stmt)).all()
    return list(statuses)


_STAGE_ORDER = [StageEnum.PRE, StageEnum.CONTRACT, StageEnum.POST]


async def get_checklist_progress(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    stage: StageEnum | None = None,
) -> ChecklistProgressData:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 진행률을 조회할 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID
        stage (StageEnum | None): 집계 대상 단계 필터 (선택적)

    Output:
        ChecklistProgressData: 전체 진행률 및 단계별 진행률

    Exception:
        NestNotFoundException(404): 해당 nest_id의 둥지가 존재하지 않을 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닐 경우

    Description:
        둥지 존재 여부와 소유 권한을 검증한 뒤 단계별 진행률을 집계합니다.
        stage 필터가 없으면 PRE → CONTRACT → POST 순으로 전체 단계를 집계하고,
        있으면 해당 단계만 집계합니다.
        progress_percent는 checked / total * 100을 반올림한 값이며, total이 0이면 0입니다.
    """
    nest = await db.scalar(select(Nest).where(Nest.id == nest_id))
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    # 자식 항목을 가진 부모 항목 제외: parent_id로 참조되는 항목은 집계 대상에서 제외
    parent_ids_subq = select(ChecklistItem.parent_id).where(
        ChecklistItem.parent_id.isnot(None)
    )

    stmt = (
        select(
            ChecklistItem.stage,
            func.count().label("total"),
            func.sum(case((ChecklistStatus.is_checked, 1), else_=0)).label("checked"),
        )
        .join(ChecklistItem, ChecklistStatus.item_id == ChecklistItem.id)
        .where(ChecklistStatus.nest_id == nest_id)
        .where(ChecklistItem.id.not_in(parent_ids_subq))
        .group_by(ChecklistItem.stage)
    )

    if stage is not None:
        stmt = stmt.where(ChecklistItem.stage == stage)

    rows = (await db.execute(stmt)).all()

    # PRE → CONTRACT → POST 순 정렬
    stage_map = {row.stage: row for row in rows}
    target_stages = [stage] if stage is not None else _STAGE_ORDER
    by_stage = [
        StageProgressData(
            stage=s,
            total=stage_map[s].total if s in stage_map else 0,
            checked=stage_map[s].checked if s in stage_map else 0,
            progress_percent=(
                round(stage_map[s].checked / stage_map[s].total * 100)
                if s in stage_map and stage_map[s].total > 0
                else 0
            ),
        )
        for s in target_stages
    ]

    total = sum(s.total for s in by_stage)
    checked = sum(s.checked for s in by_stage)
    progress_percent = round(checked / total * 100) if total > 0 else 0

    return ChecklistProgressData(
        total=total,
        checked=checked,
        progress_percent=progress_percent,
        by_stage=by_stage,
    )


async def toggle_checklist_item(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    status_id: uuid.UUID,
    is_checked: bool,
) -> list[tuple[int, bool]]:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 체크리스트 항목이 속한 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID
        status_id (uuid.UUID): 토글할 ChecklistStatus ID
        is_checked (bool): 변경할 체크 여부

    Output:
        list[tuple[int, bool]]: 변경된 (item_id, is_checked) 목록 — 부모/자식 cascade 포함

    Exception:
        NestNotFoundException(404): 해당 nest_id의 둥지가 존재하지 않을 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닐 경우
        ChecklistStatusNotFoundException(404): 해당 status_id의 ChecklistStatus가 없을 경우

    Description:
        둥지 존재 여부와 소유 권한을 검증한 뒤 is_checked를 업데이트합니다.
        - 토글 항목이 그룹(부모)이면 모든 자식 항목에 동일한 값을 적용합니다.
        - 토글 항목이 자식이면, 형제 항목이 모두 체크된 경우 부모도 체크하고
          하나라도 미체크이면 부모를 미체크합니다.
        변경된 모든 항목의 (item_id, is_checked) 목록을 반환합니다.
    """
    nest = await db.scalar(select(Nest).where(Nest.id == nest_id))
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    checklist_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.id == status_id,
            ChecklistStatus.nest_id == nest_id,
        )
    )
    if checklist_status is None:
        raise ChecklistStatusNotFoundException()

    item_id = checklist_status.item_id
    checklist_item = await db.get(ChecklistItem, item_id)
    changed: list[tuple[int, bool]] = []

    if checklist_item and checklist_item.parent_id is None:
        # 그룹(부모) 항목 — 자식 전체에 cascade
        child_items = (
            await db.scalars(
                select(ChecklistItem).where(ChecklistItem.parent_id == item_id)
            )
        ).all()
        child_ids = [c.id for c in child_items]

        child_statuses = (
            await db.scalars(
                select(ChecklistStatus).where(
                    ChecklistStatus.nest_id == nest_id,
                    ChecklistStatus.item_id.in_(child_ids),
                )
            )
        ).all()
        for cs in child_statuses:
            cs.is_checked = is_checked
            changed.append((cs.item_id, is_checked))

        checklist_status.is_checked = is_checked
        changed.append((item_id, is_checked))

    else:
        # 자식 항목 — 토글 후 형제 전체 체크 여부로 부모 상태 결정
        checklist_status.is_checked = is_checked
        changed.append((item_id, is_checked))

        if checklist_item and checklist_item.parent_id is not None:
            parent_id = checklist_item.parent_id

            sibling_ids = (
                await db.scalars(
                    select(ChecklistItem.id).where(
                        ChecklistItem.parent_id == parent_id,
                        ChecklistItem.id != item_id,
                    )
                )
            ).all()

            sibling_statuses = (
                await db.scalars(
                    select(ChecklistStatus).where(
                        ChecklistStatus.nest_id == nest_id,
                        ChecklistStatus.item_id.in_(sibling_ids),
                    )
                )
            ).all()

            all_checked = is_checked and all(s.is_checked for s in sibling_statuses)

            parent_status = await db.scalar(
                select(ChecklistStatus).where(
                    ChecklistStatus.nest_id == nest_id,
                    ChecklistStatus.item_id == parent_id,
                )
            )
            if parent_status and parent_status.is_checked != all_checked:
                parent_status.is_checked = all_checked
                changed.append((parent_id, all_checked))

    await db.commit()
    return changed
