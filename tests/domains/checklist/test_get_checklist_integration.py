from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.domains.checklist.factory.item_keys import (
    BROKERAGE_FEE,
    BUILDING_ANALYZE,
    BUILDING_ISSUE,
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
    cs = ChecklistStatus(
        nest_id=nest_id,
        item_key=item_key,
        status=status,
    )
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
    return f"/api/v1/nests/{nest_id}/checklist"


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_checklist_integration_returns_correct_count(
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
        AssertionError: 반환된 항목 수가 DB 삽입 수와 다를 경우

    Description:
        실제 DB에 삽입한 ChecklistStatus 수만큼 응답에 포함되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(db_session, nest.id, REGISTRY_ISSUE)
    await _create_checklist_status(db_session, nest.id, BUILDING_ISSUE)
    await _create_checklist_status(db_session, nest.id, BROKERAGE_FEE)

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    assert response.status_code == 200
    assert len(response.json()["data"]) == 3


@pytest.mark.asyncio
async def test_get_checklist_integration_reflects_status(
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
        AssertionError: status 값이 DB와 다를 경우

    Description:
        DB에 저장된 status 값이 응답에 정확히 반영되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    s1 = await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.TODO
    )
    s2 = await _create_checklist_status(
        db_session, nest.id, BUILDING_ISSUE, ChecklistStatusEnum.SUCCESS
    )

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    data = {item["item_key"]: item["status"] for item in response.json()["data"]}
    assert data[s1.item_key] == ChecklistStatusEnum.TODO.value
    assert data[s2.item_key] == ChecklistStatusEnum.SUCCESS.value


@pytest.mark.asyncio
async def test_get_checklist_integration_returns_403_for_other_user(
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
async def test_get_checklist_integration_returns_404_for_nonexistent_nest(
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
async def test_get_checklist_integration_item_fields_match_db(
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
        AssertionError: 응답의 item_key·status 값이 DB 저장 값과 다를 경우

    Description:
        응답에 포함된 item_key와 status가 DB에 저장된 값과 일치하는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, status=ChecklistStatusEnum.TODO
    )

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    item = response.json()["data"][0]
    assert item["item_key"] == REGISTRY_ISSUE
    assert item["status"] == ChecklistStatusEnum.TODO.value


@pytest.mark.asyncio
async def test_get_checklist_integration_filters_by_stage(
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
        ?stage=PRE 쿼리 파라미터를 전달하면 PRE 단계 항목(REGISTRY_ISSUE)만 반환되고
        CONTRACT 단계 항목(BROKERAGE_FEE)은 포함되지 않는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    pre_status = await _create_checklist_status(db_session, nest.id, REGISTRY_ISSUE)
    await _create_checklist_status(db_session, nest.id, BROKERAGE_FEE)

    response = await client_with_db.get(
        _url(nest.id) + "?stage=PRE",
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 1
    assert data[0]["item_key"] == pre_status.item_key


@pytest.mark.asyncio
async def test_get_checklist_integration_returns_all_without_stage_filter(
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
        AssertionError: 반환된 항목 수가 DB 삽입 수와 다를 경우

    Description:
        stage 파라미터 없이 요청하면 모든 단계 항목이 반환되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    await _create_checklist_status(db_session, nest.id, REGISTRY_ISSUE)
    await _create_checklist_status(db_session, nest.id, BROKERAGE_FEE)
    await _create_checklist_status(db_session, nest.id, BUILDING_ANALYZE)

    response = await client_with_db.get(_url(nest.id), headers=_auth_headers(user.id))

    assert response.status_code == 200
    assert len(response.json()["data"]) == 3
