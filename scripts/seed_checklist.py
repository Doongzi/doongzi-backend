"""
체크리스트 마스터 데이터 시드 스크립트

삽입 대상:
  1. PropertyType    - 주택 유형 5종
  2. ChecklistStatus - ChecklistStatus가 없는 기존 둥지 초기화 (팩토리 파이프라인)
  3. SampleNest      - 시나리오 A 샘플 둥지 (APARTMENT/JEONSE/서울 강남구)

멱등성:
  - PropertyType   : code 기준 upsert
  - ChecklistStatus: 이미 존재하는 둥지는 건너뜀
  - SampleNest     : 동일 address_road+address_detail+user 닉네임으로 중복 방지

실행:
  uv run python -m scripts.seed_checklist
"""

import asyncio
import uuid
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.session import async_session_factory
from app.domains.checklist.factory import NestContext, build_checklist_keys
from app.domains.checklist.factory.pipeline import PREREQUISITE_MAP
from app.models.checklist import ChecklistStatus
from app.models.enums import (
    ChecklistStatusEnum,
    ContractTypeEnum,
    PropertyTypeEnum,
    ProviderEnum,
)
from app.models.nest import Nest, PropertyType
from app.models.user import User

# ---------------------------------------------------------------------------
# PropertyType 시드
# ---------------------------------------------------------------------------

PROPERTY_TYPE_SEEDS: list[tuple[PropertyTypeEnum, str]] = [
    (PropertyTypeEnum.APARTMENT, "아파트"),
    (PropertyTypeEnum.OFFICETEL, "오피스텔"),
    (PropertyTypeEnum.VILLA, "연립다세대"),
    (PropertyTypeEnum.DETACHED, "단독"),
    (PropertyTypeEnum.DAGAGU, "다가구"),
]

# ---------------------------------------------------------------------------
# 시드 실행
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 시나리오 A 샘플 둥지
# ---------------------------------------------------------------------------

# REGISTRY_ISSUE가 이미 완료된 상태 (SUCCESS)를 시뮬레이션
# → REGISTRY_ANALYZE, INSURANCE_CHECK_OTHERS: TODO (선행 완료)
# → BUILDING_ANALYZE: LOCKED (BUILDING_ISSUE 미완료)
_SCENARIO_A_SUCCESS_KEYS = {"REGISTRY_ISSUE"}

_SCENARIO_A = dict(
    nickname="둥지샘플A",
    email="sample_a@doongzi.dev",
    address_road="서울특별시 강남구 테헤란로 123",
    address_detail="101동 1001호",
    name="강남 샘플 둥지",
    deposit=700_000_000,  # 7억 원
    rent=0,
    property_type=PropertyTypeEnum.APARTMENT,
    contract_type=ContractTypeEnum.JEONSE,
)


async def seed_sample_nest(session) -> None:
    """
    Input:
        session (AsyncSession): 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        시나리오 A 샘플 둥지를 생성하고 ChecklistStatus를 초기화합니다.
        REGISTRY_ISSUE는 SUCCESS, 해당 항목의 선행 조건인 REGISTRY_ANALYZE와
        INSURANCE_CHECK_OTHERS는 TODO, 나머지는 PREREQUISITE_MAP 기준으로 설정합니다.
        동일 닉네임의 유저와 address가 이미 존재하면 건너뜁니다.
    """
    # 1. 샘플 유저 upsert
    user = await session.scalar(
        select(User).where(User.nickname == _SCENARIO_A["nickname"])
    )
    if user is None:
        user = User(
            id=uuid.uuid4(),
            nickname=_SCENARIO_A["nickname"],
            email=_SCENARIO_A["email"],
            provider=ProviderEnum.LOCAL,
        )
        session.add(user)
        await session.flush()
        print(f"  [SampleUser] 생성: {user.nickname}")
    else:
        print(f"  [SampleUser] 건너뜀: {user.nickname}")

    # 2. 샘플 둥지 upsert
    nest = await session.scalar(
        select(Nest).where(
            Nest.user_id == user.id,
            Nest.address_road == _SCENARIO_A["address_road"],
            Nest.address_detail == _SCENARIO_A["address_detail"],
        )
    )
    if nest is not None:
        print(f"  [SampleNest] 건너뜀: {nest.name}")
        return

    property_type_row = await session.scalar(
        select(PropertyType).where(PropertyType.code == _SCENARIO_A["property_type"])
    )
    if property_type_row is None:
        print("  [SampleNest] PropertyType 없음, 건너뜀")
        return

    nest = Nest(
        user_id=user.id,
        type_id=property_type_row.id,
        name=_SCENARIO_A["name"],
        address_road=_SCENARIO_A["address_road"],
        address_detail=_SCENARIO_A["address_detail"],
        contract_type=_SCENARIO_A["contract_type"],
        deposit=_SCENARIO_A["deposit"],
        rent=_SCENARIO_A["rent"],
        memo="시드 스크립트로 생성된 시나리오 A 샘플 둥지",
    )
    session.add(nest)
    await session.flush()
    print(f"  [SampleNest] 생성: {nest.name} (id={nest.id})")

    # 3. ChecklistStatus 초기화
    ctx = NestContext(
        property_type=_SCENARIO_A["property_type"],
        contract_type=_SCENARIO_A["contract_type"],
        deposit=_SCENARIO_A["deposit"] // 10_000,
        rent=_SCENARIO_A["rent"] // 10_000,
        address_road=_SCENARIO_A["address_road"],
    )
    keys = build_checklist_keys(ctx)
    keys_set = set(keys)

    statuses = []
    for key in keys:
        if key in _SCENARIO_A_SUCCESS_KEYS:
            status = ChecklistStatusEnum.SUCCESS
        elif all(
            p in _SCENARIO_A_SUCCESS_KEYS for p in PREREQUISITE_MAP.get(key, [])
        ) and PREREQUISITE_MAP.get(key):
            # 선행 항목이 모두 SUCCESS이므로 잠금 해제
            status = ChecklistStatusEnum.TODO
        elif any(p in keys_set for p in PREREQUISITE_MAP.get(key, [])):
            status = ChecklistStatusEnum.LOCKED
        else:
            status = ChecklistStatusEnum.TODO
        statuses.append(ChecklistStatus(nest_id=nest.id, item_key=key, status=status))

    session.add_all(statuses)
    await session.flush()
    print(f"  [SampleChecklist] {len(statuses)}개 항목 초기화 완료")


async def main() -> None:
    async with async_session_factory() as session:
        # 1. PropertyType upsert
        for code, name in PROPERTY_TYPE_SEEDS:
            result = await session.execute(
                select(PropertyType).where(PropertyType.code == code)
            )
            pt = result.scalar_one_or_none()
            if pt is None:
                pt = PropertyType(code=code, name=name)
                session.add(pt)
                await session.flush()
                print(f"  [PropertyType] 생성: {name}")
            else:
                print(f"  [PropertyType] 건너뜀: {name}")

        await session.commit()

        # 2. 기존 둥지 중 ChecklistStatus가 없는 둥지 초기화 (팩토리 파이프라인)
        nests = (
            await session.scalars(
                select(Nest).options(selectinload(Nest.property_type))
            )
        ).all()
        checklist_init_count = 0
        for nest in nests:
            existing_status = await session.scalar(
                select(ChecklistStatus)
                .where(ChecklistStatus.nest_id == nest.id)
                .limit(1)
            )
            if existing_status is not None:
                continue

            if nest.property_type is None:
                print(f"  [경고] 둥지 {nest.id} — property_type 없음, 건너뜀")
                continue

            ctx = NestContext(
                property_type=nest.property_type.code,
                contract_type=nest.contract_type,
                deposit=nest.deposit // 10_000,
                rent=nest.rent // 10_000,
                address_road=nest.address_road,
            )
            keys = build_checklist_keys(ctx)
            keys_set = set(keys)
            session.add_all(
                [
                    ChecklistStatus(
                        nest_id=nest.id,
                        item_key=key,
                        status=(
                            ChecklistStatusEnum.LOCKED
                            if any(p in keys_set for p in PREREQUISITE_MAP.get(key, []))
                            else ChecklistStatusEnum.TODO
                        ),
                    )
                    for key in keys
                ]
            )
            checklist_init_count += 1

        await session.commit()

        # 3. 시나리오 A 샘플 둥지 생성
        await seed_sample_nest(session)
        await session.commit()

        print("\n시드 완료")
        print(f"  ChecklistStatus 초기화 둥지: {checklist_init_count}개")


if __name__ == "__main__":
    asyncio.run(main())
