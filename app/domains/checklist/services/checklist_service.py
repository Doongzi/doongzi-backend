import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.exceptions import ChecklistStatusNotFoundException
from app.domains.checklist.factory.item_keys import GROUP_KEYS, ITEM_KEY_STAGE_MAP
from app.domains.checklist.schemas import ChecklistProgressData, StageProgressData
from app.domains.nest.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)
from app.models.checklist import ChecklistStatus
from app.models.enums import ChecklistStatusEnum, StageEnum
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
        .order_by(ChecklistStatus.created_at)
    )

    statuses = (await db.scalars(stmt)).all()

    if stage is not None:
        statuses = [s for s in statuses if ITEM_KEY_STAGE_MAP.get(s.item_key) == stage]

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

    statuses = (
        await db.scalars(
            select(ChecklistStatus).where(ChecklistStatus.nest_id == nest_id)
        )
    ).all()

    # 그룹(컨테이너) 항목 제외, stage 매핑 가능한 항목만 집계
    leaf_statuses = [
        s
        for s in statuses
        if s.item_key not in GROUP_KEYS and s.item_key in ITEM_KEY_STAGE_MAP
    ]

    if stage is not None:
        leaf_statuses = [
            s for s in leaf_statuses if ITEM_KEY_STAGE_MAP[s.item_key] == stage
        ]

    target_stages = [stage] if stage is not None else _STAGE_ORDER
    by_stage = []
    for s in target_stages:
        stage_items = [
            ls for ls in leaf_statuses if ITEM_KEY_STAGE_MAP[ls.item_key] == s
        ]
        total_s = len(stage_items)
        checked_s = sum(
            1 for ls in stage_items if ls.status == ChecklistStatusEnum.SUCCESS
        )
        by_stage.append(
            StageProgressData(
                stage=s,
                total=total_s,
                checked=checked_s,
                progress_percent=round(checked_s / total_s * 100) if total_s > 0 else 0,
            )
        )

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
    status: ChecklistStatusEnum,
) -> list[tuple[uuid.UUID, ChecklistStatusEnum]]:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 체크리스트 항목이 속한 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID
        status_id (uuid.UUID): 변경할 ChecklistStatus ID
        status (ChecklistStatusEnum): 변경할 상태 (TODO 또는 SUCCESS)

    Output:
        list[tuple[uuid.UUID, ChecklistStatusEnum]]: 변경된 (status_id, status) 목록
            (토글 대상 + cascade로 변경된 의존 항목 포함)

    Exception:
        NestNotFoundException(404): 해당 nest_id의 둥지가 존재하지 않을 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닐 경우
        ChecklistStatusNotFoundException(404): 해당 status_id의 ChecklistStatus가 없을 경우

    Description:
        둥지 소유 권한을 검증한 뒤 단일 ChecklistStatus의 상태를 변경합니다.
        LOCKED 상태는 요청으로 직접 지정할 수 없으며, TODO·SUCCESS만 허용합니다.

        Cascade 규칙 (PREREQUISITE_MAP 기준):
        - SUCCESS 전환 시: 해당 item_key를 선행 조건으로 가진 LOCKED 항목 중,
          나머지 선행 조건이 모두 SUCCESS인 경우에만 → TODO (다중 선행 조건 지원)
        - TODO 전환 시: 해당 item_key를 선행 조건으로 가진 TODO·SUCCESS 항목 → LOCKED
    """
    from app.domains.checklist.factory.pipeline import PREREQUISITE_MAP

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

    checklist_status.status = status
    changed: list[tuple[uuid.UUID, ChecklistStatusEnum]] = [
        (checklist_status.id, checklist_status.status)
    ]

    # cascade: 이 item_key를 prerequisite로 갖는 의존 항목들을 조회
    toggled_key = checklist_status.item_key
    dependent_keys = [
        k for k, prereqs in PREREQUISITE_MAP.items() if toggled_key in prereqs
    ]

    if dependent_keys:
        dependents = (
            await db.scalars(
                select(ChecklistStatus).where(
                    ChecklistStatus.nest_id == nest_id,
                    ChecklistStatus.item_key.in_(dependent_keys),
                )
            )
        ).all()

        for dep in dependents:
            if status == ChecklistStatusEnum.SUCCESS:
                # 선행 완료 → 나머지 선행 조건도 모두 SUCCESS인 경우에만 잠금 해제
                if dep.status == ChecklistStatusEnum.LOCKED:
                    other_prereqs = [
                        p for p in PREREQUISITE_MAP[dep.item_key] if p != toggled_key
                    ]
                    if other_prereqs:
                        other_statuses = (
                            await db.scalars(
                                select(ChecklistStatus).where(
                                    ChecklistStatus.nest_id == nest_id,
                                    ChecklistStatus.item_key.in_(other_prereqs),
                                )
                            )
                        ).all()
                        all_done = all(
                            s.status == ChecklistStatusEnum.SUCCESS
                            for s in other_statuses
                        )
                    else:
                        all_done = True
                    if all_done:
                        dep.status = ChecklistStatusEnum.TODO
                        changed.append((dep.id, dep.status))
            else:
                # 선행 미완료 → TODO·SUCCESS 항목 재잠금
                if dep.status in (
                    ChecklistStatusEnum.TODO,
                    ChecklistStatusEnum.SUCCESS,
                ):
                    dep.status = ChecklistStatusEnum.LOCKED
                    changed.append((dep.id, dep.status))

    await db.commit()
    return changed
