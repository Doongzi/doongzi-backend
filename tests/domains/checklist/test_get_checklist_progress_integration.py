from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.domains.checklist.factory.item_keys import (
    BALANCE_CHECK,
    BROKERAGE_FEE,
    BUILDING_ISSUE,
    REGISTRY_ANALYZE,
    REGISTRY_CHECK,
    REGISTRY_ISSUE,
)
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
    item_key: str,
    status: ChecklistStatusEnum = ChecklistStatusEnum.TODO,
) -> ChecklistStatus:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        nest_id (uuid.UUID): 연결할 둥지 ID
        item_key (str): 팩토리 파이프라인 기반 항목 키
        status (ChecklistStatusEnum): 진행 상태 (기본값: TODO)

    Output:
        ChecklistStatus: 저장된 ChecklistStatus ORM 객체

    Exception:
        없음

    Description:
        ChecklistStatus를 실제 DB에 삽입합니다.
    """
    cs = ChecklistStatus(nest_id=nest_id, item_key=item_key, status=status)
    db_session.add(cs)
    await db_session.commit()
    await db_session.refresh(cs)
    return cs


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
        PRE 2개(SUCCESS 2) + CONTRACT 1개(TODO) + PRE 1개(TODO) = total 4, checked 2
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.SUCCESS
    )
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ANALYZE, ChecklistStatusEnum.SUCCESS
    )
    await _create_checklist_status(
        db_session, nest.id, BUILDING_ISSUE, ChecklistStatusEnum.TODO
    )
    await _create_checklist_status(
        db_session, nest.id, BROKERAGE_FEE, ChecklistStatusEnum.TODO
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
        항목이 없는 POST는 total=0, checked=0으로 포함되어야 합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.SUCCESS
    )
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ANALYZE, ChecklistStatusEnum.TODO
    )
    await _create_checklist_status(
        db_session, nest.id, BROKERAGE_FEE, ChecklistStatusEnum.SUCCESS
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
    await _create_checklist_status(db_session, nest.id, BALANCE_CHECK)
    await _create_checklist_status(db_session, nest.id, REGISTRY_ISSUE)
    await _create_checklist_status(db_session, nest.id, BROKERAGE_FEE)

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
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.SUCCESS
    )
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ANALYZE, ChecklistStatusEnum.TODO
    )
    await _create_checklist_status(
        db_session, nest.id, BROKERAGE_FEE, ChecklistStatusEnum.SUCCESS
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
async def test_get_checklist_progress_integration_excludes_group_items(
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
        AssertionError: 그룹 항목이 집계에 포함되는 경우

    Description:
        GROUP_KEYS(REGISTRY_CHECK 등)는 progress 집계에서 제외되고,
        그 하위 항목(REGISTRY_ISSUE, REGISTRY_ANALYZE)만 total에 포함되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)

    # 그룹 항목 (집계 제외)
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_CHECK, ChecklistStatusEnum.SUCCESS
    )
    # 하위 항목 2개
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.SUCCESS
    )
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ANALYZE, ChecklistStatusEnum.TODO
    )

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 2
    assert data["checked"] == 1
    assert data["progress_percent"] == 50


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
