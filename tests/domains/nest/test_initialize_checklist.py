from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.nest.exceptions import (
    NestChecklistAlreadyInitializedException,
    NestTypeItemNotFoundException,
)
from app.domains.nest.service import initialize_checklist_for_nest
from app.models.checklist import ChecklistItem
from app.models.enums import (
    ContractTypeEnum,
    PriorityEnum,
    PropertyTypeEnum,
    ProviderEnum,
    StageEnum,
)
from app.models.nest import Nest, PropertyType, TypeItemMapping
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


async def _create_checklist_item(
    db: AsyncSession, title: str = "항목"
) -> ChecklistItem:
    """
    Input:
        db (AsyncSession): 테스트 롤백용 비동기 DB 세션
        title (str): 체크리스트 항목 제목 (기본값: "항목")

    Output:
        ChecklistItem: 저장된 ChecklistItem ORM 객체

    Exception:
        없음

    Description:
        테스트용 ChecklistItem을 DB에 삽입합니다.
    """
    item = ChecklistItem(
        stage=StageEnum.PRE,
        title=title,
        content={"text": title},
        priority=PriorityEnum.REQUIRED,
    )
    db.add(item)
    await db.flush()
    return item


async def _create_type_item_mapping(
    db: AsyncSession, type_id: int, item_id: int
) -> TypeItemMapping:
    """
    Input:
        db (AsyncSession): 테스트 롤백용 비동기 DB 세션
        type_id (int): 주택 유형 ID
        item_id (int): 체크리스트 항목 ID

    Output:
        TypeItemMapping: 저장된 TypeItemMapping ORM 객체

    Exception:
        없음

    Description:
        주택 유형과 체크리스트 항목 간의 매핑 레코드를 DB에 삽입합니다.
    """
    mapping = TypeItemMapping(type_id=type_id, item_id=item_id)
    db.add(mapping)
    await db.flush()
    return mapping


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
        contract_type=ContractTypeEnum.WOLSE,
        deposit=50000000,
        rent=500000,
        name="테스트 둥지",
    )
    db.add(nest)
    await db.flush()
    return nest


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------


async def test_initialize_creates_correct_count(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        type_id에 매핑된 item 수만큼 ChecklistStatus가 생성되는지 확인합니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    items = [await _create_checklist_item(db_session, f"항목{i}") for i in range(3)]
    for item in items:
        await _create_type_item_mapping(db_session, pt.id, item.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, pt.id)

    assert len(statuses) == 3


async def test_all_statuses_unchecked(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        없음

    Description:
        생성된 모든 ChecklistStatus의 is_checked가 False인지 확인합니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    for i in range(2):
        item = await _create_checklist_item(db_session, f"항목{i}")
        await _create_type_item_mapping(db_session, pt.id, item.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, pt.id)

    assert all(s.is_checked is False for s in statuses)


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

    item = await _create_checklist_item(db_session, "항목1")
    await _create_type_item_mapping(db_session, pt.id, item.id)

    await initialize_checklist_for_nest(db_session, nest.id, pt.id)

    with pytest.raises(NestChecklistAlreadyInitializedException) as exc_info:
        await initialize_checklist_for_nest(db_session, nest.id, pt.id)

    assert exc_info.value.status_code == 409


async def test_initialize_invalid_type_raises_not_found(db_session: AsyncSession):
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        NestTypeItemNotFoundException(404): 존재하지 않는 type_id 전달 시 발생

    Description:
        매핑된 항목이 없는 type_id 전달 시 404 예외가 발생하는지 확인합니다.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, user.id, pt.id)

    non_existent_type_id = 99999

    with pytest.raises(NestTypeItemNotFoundException) as exc_info:
        await initialize_checklist_for_nest(db_session, nest.id, non_existent_type_id)

    assert exc_info.value.status_code == 404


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

    item = await _create_checklist_item(db_session, "항목1")
    await _create_type_item_mapping(db_session, pt.id, item.id)

    statuses = await initialize_checklist_for_nest(db_session, nest.id, pt.id)

    assert all(s.nest_id == nest.id for s in statuses)
