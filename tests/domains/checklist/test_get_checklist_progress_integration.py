from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.checklist import ChecklistItem, ChecklistStatus
from app.models.enums import (
    ContractTypeEnum,
    PriorityEnum,
    PropertyTypeEnum,
    ProviderEnum,
    StageEnum,
)
from app.models.nest import Nest, PropertyType
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(db_session: AsyncSession) -> User:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        User: 저장된 User ORM 객체

    Exception:
        없음

    Description:
        테스트마다 고유한 email·nickname을 생성하여 실제 DB에 삽입합니다.
    """
    suffix = uuid.uuid4().hex[:8]
    user = User(
        email=f"test_{suffix}@example.com",
        nickname=f"테스터{suffix}",
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_nest(db_session: AsyncSession, user_id: uuid.UUID) -> Nest:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        user_id (uuid.UUID): 둥지 소유자 ID

    Output:
        Nest: 저장된 Nest ORM 객체

    Exception:
        없음

    Description:
        PropertyType과 Nest를 실제 DB에 삽입합니다.
    """
    pt = PropertyType(code=PropertyTypeEnum.APARTMENT, name="아파트")
    db_session.add(pt)
    await db_session.commit()
    await db_session.refresh(pt)

    nest = Nest(
        user_id=user_id,
        type_id=pt.id,
        address_road="서울특별시 강남구 테헤란로 1",
        contract_type=ContractTypeEnum.WOLSE,
        deposit=50000000,
        rent=500000,
        name="테스트 둥지",
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


async def _create_checklist_status(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    stage: StageEnum,
    is_checked: bool = False,
    title: str = "항목",
    parent_id: int | None = None,
) -> ChecklistStatus:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        nest_id (uuid.UUID): 연결할 둥지 ID
        stage (StageEnum): 체크리스트 항목 단계
        is_checked (bool): 체크 여부 (기본값: False)
        title (str): 체크리스트 항목 제목 (기본값: "항목")
        parent_id (int | None): 부모 항목 ID (기본값: None)

    Output:
        ChecklistStatus: 저장된 ChecklistStatus ORM 객체

    Exception:
        없음

    Description:
        ChecklistItem과 ChecklistStatus를 실제 DB에 삽입합니다.
    """
    item = ChecklistItem(
        stage=stage,
        title=title,
        content={"text": title},
        priority=PriorityEnum.REQUIRED,
        parent_id=parent_id,
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)

    status = ChecklistStatus(
        nest_id=nest_id, item_id=item.id, item_key=title, is_checked=is_checked
    )
    db_session.add(status)
    await db_session.commit()
    await db_session.refresh(status)
    return status


def _auth_headers(user_id: uuid.UUID) -> dict[str, str]:
    """
    Input:
        user_id (uuid.UUID): 토큰을 발급할 사용자 ID

    Output:
        dict[str, str]: Authorization Bearer 헤더

    Exception:
        없음

    Description:
        테스트용 access token을 생성하여 Authorization 헤더로 반환합니다.
    """
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


def _url(nest_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/checklist/progress"


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_returns_correct_totals(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: total, checked, progress_percent 값이 예상과 다를 경우

    Description:
        DB에 삽입한 ChecklistStatus를 기반으로 total, checked, progress_percent가
        올바르게 계산되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE, is_checked=True)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE, is_checked=True)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE, is_checked=False)
    await _create_checklist_status(
        db_session, nest.id, StageEnum.CONTRACT, is_checked=False
    )

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 4
    assert data["checked"] == 2
    assert data["progress_percent"] == 50


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_by_stage_values(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: by_stage의 단계별 값이 예상과 다를 경우

    Description:
        by_stage 배열에 각 단계별 total, checked 값이 올바르게 집계되는지 확인합니다.
        단계가 없는 POST는 total=0, checked=0으로 포함되어야 합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE, is_checked=True)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE, is_checked=False)
    await _create_checklist_status(
        db_session, nest.id, StageEnum.CONTRACT, is_checked=True
    )

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    assert response.status_code == 200
    by_stage = {s["stage"]: s for s in response.json()["data"]["by_stage"]}

    assert by_stage["PRE"]["total"] == 2
    assert by_stage["PRE"]["checked"] == 1
    assert by_stage["PRE"]["progress_percent"] == 50
    assert by_stage["CONTRACT"]["total"] == 1
    assert by_stage["CONTRACT"]["checked"] == 1
    assert by_stage["CONTRACT"]["progress_percent"] == 100
    assert by_stage["POST"]["total"] == 0
    assert by_stage["POST"]["checked"] == 0
    assert by_stage["POST"]["progress_percent"] == 0


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_by_stage_order(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: by_stage 순서가 PRE → CONTRACT → POST가 아닌 경우

    Description:
        stage 파라미터 없이 조회 시 by_stage가 PRE → CONTRACT → POST 순으로
        반환되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(db_session, nest.id, StageEnum.POST)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE)
    await _create_checklist_status(db_session, nest.id, StageEnum.CONTRACT)

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    stages = [s["stage"] for s in response.json()["data"]["by_stage"]]
    assert stages == ["PRE", "CONTRACT", "POST"]


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_filters_by_stage(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: stage 필터 결과가 예상과 다를 경우

    Description:
        ?stage=PRE 쿼리 파라미터를 전달하면 PRE 단계만 집계되고
        by_stage에 PRE 항목 1개만 포함되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE, is_checked=True)
    await _create_checklist_status(db_session, nest.id, StageEnum.PRE, is_checked=False)
    await _create_checklist_status(
        db_session, nest.id, StageEnum.CONTRACT, is_checked=True
    )

    response = await client_with_db.get(
        _url(nest.id) + "?stage=PRE", headers=_auth_headers(user.id)
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 2
    assert data["checked"] == 1
    assert data["progress_percent"] == 50
    assert len(data["by_stage"]) == 1
    assert data["by_stage"][0]["stage"] == "PRE"


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_empty_returns_zero(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: 빈 체크리스트 응답이 예상과 다를 경우

    Description:
        ChecklistStatus가 없는 둥지 조회 시 total=0, checked=0, progress_percent=0을
        반환하는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0
    assert data["checked"] == 0
    assert data["progress_percent"] == 0


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_returns_403_for_other_user(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: 응답 코드가 403이 아닌 경우

    Description:
        둥지 소유자가 아닌 사용자가 조회하면 403을 반환하는지 확인합니다.
    """
    owner = await _create_user(db_session)
    other = await _create_user(db_session)
    nest = await _create_nest(db_session, owner.id)

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(other.id))

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_returns_404_for_nonexistent_nest(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: 응답 코드가 404가 아닌 경우

    Description:
        존재하지 않는 nest_id로 조회하면 404를 반환하는지 확인합니다.
    """
    user = await _create_user(db_session)

    response = await client_with_db.get(
        _url(uuid.uuid4()), headers=_auth_headers(user.id)
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_checklist_progress_integration_excludes_parent_items(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Input:
        client_with_db (AsyncClient): 실제 DB/Redis가 연동된 HTTP 테스트 클라이언트
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션

    Output:
        없음

    Exception:
        AssertionError: 부모 항목이 집계에 포함되는 경우

    Description:
        자식 항목을 가진 부모 항목은 집계에서 제외되고,
        자식 항목만 total에 포함되는지 확인합니다.
        부모 1개(checked) + 자식 2개(1 checked, 1 unchecked) 구성 시
        total=2, checked=1이어야 합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)

    # 부모 항목 (자식이 있으므로 집계 제외 대상)
    parent_status = await _create_checklist_status(
        db_session, nest.id, StageEnum.PRE, is_checked=True, title="부모 항목"
    )
    parent_item_id = parent_status.item_id

    # 자식 항목 2개
    await _create_checklist_status(
        db_session,
        nest.id,
        StageEnum.PRE,
        is_checked=True,
        title="자식 항목 1",
        parent_id=parent_item_id,
    )
    await _create_checklist_status(
        db_session,
        nest.id,
        StageEnum.PRE,
        is_checked=False,
        title="자식 항목 2",
        parent_id=parent_item_id,
    )

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 2
    assert data["checked"] == 1
    assert data["progress_percent"] == 50
