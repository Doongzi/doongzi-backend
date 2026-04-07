from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.factory.context import NestContext
from app.domains.checklist.factory.item_keys import (
    BUILDING_ANALYZE,
    BUILDING_ISSUE,
    REGISTRY_ANALYZE,
    REGISTRY_ISSUE,
)
from app.domains.nest.exceptions import NestChecklistAlreadyInitializedException
from app.domains.nest.service import initialize_checklist_for_nest
from app.models.enums import (
    ChecklistStatusEnum,
    ContractTypeEnum,
    PropertyTypeEnum,
    ProviderEnum,
)
from app.models.nest import Nest, PropertyType
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(db: AsyncSession) -> User:
    """
    Input:
        db (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        User: 저장된 User ORM 객체

    Exception:
        없음

    Description:
        테스트마다 고유한 email·nickname을 생성하여 DB에 삽입합니다.
    """
    suffix = uuid.uuid4().hex[:8]
    user = User(
        email=f"test_{suffix}@example.com",
        nickname=f"테스터{suffix}",
        provider=ProviderEnum.LOCAL,
    )
    db.add(user)
    await db.flush()
    return user


async def _create_property_type(
    db: AsyncSession, code: PropertyTypeEnum = PropertyTypeEnum.APARTMENT
) -> PropertyType:
    """
    Input:
        db (AsyncSession): 테스트 롤백용 비동기 DB 세션
        code (PropertyTypeEnum): 생성할 주택 유형 코드 (기본값: APARTMENT)

    Output:
        PropertyType: 저장된 PropertyType ORM 객체

    Exception:
        없음

    Description:
        테스트용 PropertyType을 DB에 삽입합니다.
    """
    pt = PropertyType(code=code, name=code.value)
    db.add(pt)
    await db.flush()
    return pt


async def _create_nest(db: AsyncSession, user_id: uuid.UUID, type_id: int) -> Nest:
    """
    Input:
        db (AsyncSession): 테스트 롤백용 비동기 DB 세션
        user_id (uuid.UUID): 둥지 소유자 ID
        type_id (int): 주택 유형 ID

    Output:
        Nest: 저장된 Nest ORM 객체

    Exception:
        없음

    Description:
        테스트용 Nest를 DB에 삽입합니다.
    """
    nest = Nest(
        user_id=user_id,
        type_id=type_id,
        address_road="서울특별시 강남구 테헤란로 1",
        contract_type=ContractTypeEnum.JEONSE,
        deposit=70_000_000,
        rent=0,
        name="테스트 둥지",
    )
    db.add(nest)
    await db.flush()
    return nest


def _make_context(
    property_type: PropertyTypeEnum = PropertyTypeEnum.APARTMENT,
    contract_type: ContractTypeEnum = ContractTypeEnum.JEONSE,
    deposit: int = 7000,
    rent: int = 0,
    address_road: str = "서울특별시 강남구 테헤란로 1",
) -> NestContext:
    return NestContext(
        property_type=property_type,
        contract_type=contract_type,
        deposit=deposit,
        rent=rent,
        address_road=address_road,
    )


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------


async def test_initialize_creates_statuses(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        팩토리 파이프라인이 반환한 key 수만큼 ChecklistStatus가 생성되는지 확인합니다.
    """
    from app.domains.checklist.factory.pipeline import build_checklist_keys

    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)
    ctx = _make_context()

    statuses = await initialize_checklist_for_nest(db_session, nest.id, ctx)

    expected_count = len(build_checklist_keys(ctx))
    assert len(statuses) == expected_count


async def test_item_key_set_on_all_statuses(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        생성된 모든 ChecklistStatus에 item_key가 설정되어 있는지 확인합니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, _make_context())

    assert all(s.item_key is not None for s in statuses)


async def test_locked_status_for_prerequisite_items(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        PREREQUISITE_MAP에 선행 조건이 있는 항목(REGISTRY_ANALYZE, BUILDING_ANALYZE)은
        LOCKED 상태로 초기화되는지 확인합니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, _make_context())
    status_by_key = {s.item_key: s for s in statuses}

    assert status_by_key[REGISTRY_ANALYZE].status == ChecklistStatusEnum.LOCKED
    assert status_by_key[BUILDING_ANALYZE].status == ChecklistStatusEnum.LOCKED


async def test_todo_status_for_non_prerequisite_items(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        선행 조건이 없는 항목(REGISTRY_ISSUE, BUILDING_ISSUE)은 TODO 상태로 초기화됩니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, _make_context())
    status_by_key = {s.item_key: s for s in statuses}

    assert status_by_key[REGISTRY_ISSUE].status == ChecklistStatusEnum.TODO
    assert status_by_key[BUILDING_ISSUE].status == ChecklistStatusEnum.TODO


async def test_all_statuses_not_success(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        초기화 직후 모든 ChecklistStatus의 status가 SUCCESS가 아닌지 확인합니다.
        (LOCKED 또는 TODO 상태여야 합니다)
    """
    from app.models.enums import ChecklistStatusEnum

    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, _make_context())

    assert all(s.status != ChecklistStatusEnum.SUCCESS for s in statuses)


async def test_initialize_duplicate_raises_conflict(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        NestChecklistAlreadyInitializedException(409): 동일 nest_id로 2회 호출 시 발생

    Description:
        이미 초기화된 둥지에 재초기화 시도 시 409 예외가 발생하는지 확인합니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)
    ctx = _make_context()

    await initialize_checklist_for_nest(db_session, nest.id, ctx)

    with pytest.raises(NestChecklistAlreadyInitializedException) as exc_info:
        await initialize_checklist_for_nest(db_session, nest.id, ctx)

    assert exc_info.value.status_code == 409


async def test_statuses_linked_to_correct_nest(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        반환된 ChecklistStatus의 nest_id가 입력한 nest_id와 일치하는지 확인합니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, _make_context())

    assert all(s.nest_id == nest.id for s in statuses)
