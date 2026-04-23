from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.domains.checklist.factory.item_keys import (
    BUILDING_ISSUE,
    INSURANCE_CHECK_DAGAGU,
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


def _url(nest_id: uuid.UUID, status_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/checklist/{status_id}"


# ---------------------------------------------------------------------------
# 통합 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_toggle_checklist_integration_to_success(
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
        AssertionError: 응답 코드 또는 DB 반영 값이 예상과 다를 경우

    Description:
        TODO 항목을 SUCCESS로 변경하면 200을 반환하고 DB에 반영되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    cs = await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.TODO
    )

    response = await client_with_db.patch(
        _url(nest.id, cs.id),
        json={"status": "SUCCESS"},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    updated = response.json()["data"]["updated"]
    assert len(updated) == 1
    assert updated[0]["status_id"] == str(cs.id)
    assert updated[0]["status"] == "SUCCESS"

    await db_session.refresh(cs)
    assert cs.status == ChecklistStatusEnum.SUCCESS


@pytest.mark.asyncio
async def test_toggle_checklist_integration_to_todo(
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
        AssertionError: 응답 코드 또는 DB 반영 값이 예상과 다를 경우

    Description:
        SUCCESS 항목을 TODO로 변경하면 200을 반환하고 DB에 반영되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    cs = await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.SUCCESS
    )

    response = await client_with_db.patch(
        _url(nest.id, cs.id),
        json={"status": "TODO"},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200

    await db_session.refresh(cs)
    assert cs.status == ChecklistStatusEnum.TODO


@pytest.mark.asyncio
async def test_toggle_checklist_integration_returns_403_for_other_user(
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
        둥지 소유자가 아닌 사용자가 토글을 시도하면 403을 반환하는지 확인합니다.
    """
    owner = await _create_user(db_session)
    other = await _create_user(db_session)
    nest = await _create_nest(db_session, owner.id)
    cs = await _create_checklist_status(db_session, nest.id, REGISTRY_ISSUE)

    response = await client_with_db.patch(
        _url(nest.id, cs.id),
        json={"status": "SUCCESS"},
        headers=_auth_headers(other.id),
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_toggle_checklist_integration_returns_404_for_nonexistent_nest(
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
        존재하지 않는 nest_id로 토글을 시도하면 404를 반환하는지 확인합니다.
    """
    user = await _create_user(db_session)

    response = await client_with_db.patch(
        _url(uuid.uuid4(), uuid.uuid4()),
        json={"status": "SUCCESS"},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_toggle_checklist_integration_returns_404_for_nonexistent_status(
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
        존재하지 않는 status_id로 토글을 시도하면 404를 반환하는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)

    response = await client_with_db.patch(
        _url(nest.id, uuid.uuid4()),
        json={"status": "SUCCESS"},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_toggle_checklist_integration_does_not_affect_other_nest(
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
        AssertionError: 다른 둥지의 항목이 영향을 받은 경우

    Description:
        같은 item_key라도 다른 둥지에 속한 항목은 변경되지 않는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest_a = await _create_nest(db_session, user.id)
    nest_b = await _create_nest(db_session, user.id)

    cs_a = await _create_checklist_status(
        db_session, nest_a.id, REGISTRY_ISSUE, ChecklistStatusEnum.TODO
    )
    cs_b = await _create_checklist_status(
        db_session, nest_b.id, REGISTRY_ISSUE, ChecklistStatusEnum.TODO
    )

    await client_with_db.patch(
        _url(nest_a.id, cs_a.id),
        json={"status": "SUCCESS"},
        headers=_auth_headers(user.id),
    )

    await db_session.refresh(cs_b)
    assert cs_b.status == ChecklistStatusEnum.TODO


@pytest.mark.asyncio
async def test_toggle_checklist_integration_cascade_partial_prereq_stays_locked(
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
        AssertionError: cascade 결과가 예상과 다를 경우

    Description:
        다중 선행 조건 중 하나만 SUCCESS가 되어도 의존 항목은 LOCKED를 유지합니다.
        INSURANCE_CHECK_DAGAGU는 REGISTRY_ISSUE, BUILDING_ISSUE 모두 SUCCESS여야 잠금 해제됩니다.
        REGISTRY_ISSUE만 SUCCESS로 전환하면 INSURANCE_CHECK_DAGAGU는 여전히 LOCKED입니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)

    registry_issue = await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.TODO
    )
    # BUILDING_ISSUE는 TODO로 유지 (선행 조건 미충족)
    await _create_checklist_status(
        db_session, nest.id, BUILDING_ISSUE, ChecklistStatusEnum.TODO
    )
    insurance = await _create_checklist_status(
        db_session, nest.id, INSURANCE_CHECK_DAGAGU, ChecklistStatusEnum.LOCKED
    )

    response = await client_with_db.patch(
        _url(nest.id, registry_issue.id),
        json={"status": "SUCCESS"},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    updated_ids = {item["status_id"] for item in response.json()["data"]["updated"]}
    # INSURANCE_CHECK_DAGAGU는 변경되지 않아야 함
    assert str(insurance.id) not in updated_ids

    await db_session.refresh(insurance)
    assert insurance.status == ChecklistStatusEnum.LOCKED


@pytest.mark.asyncio
async def test_toggle_checklist_integration_cascade_all_prereqs_unlocks(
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
        AssertionError: cascade 결과가 예상과 다를 경우

    Description:
        다중 선행 조건이 모두 SUCCESS가 되면 의존 항목이 LOCKED → TODO로 전환됩니다.
        BUILDING_ISSUE가 이미 SUCCESS인 상태에서 REGISTRY_ISSUE를 SUCCESS로 전환하면
        INSURANCE_CHECK_DAGAGU가 TODO로 잠금 해제되어야 합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)

    registry_issue = await _create_checklist_status(
        db_session, nest.id, REGISTRY_ISSUE, ChecklistStatusEnum.TODO
    )
    # BUILDING_ISSUE는 이미 SUCCESS
    await _create_checklist_status(
        db_session, nest.id, BUILDING_ISSUE, ChecklistStatusEnum.SUCCESS
    )
    insurance = await _create_checklist_status(
        db_session, nest.id, INSURANCE_CHECK_DAGAGU, ChecklistStatusEnum.LOCKED
    )

    response = await client_with_db.patch(
        _url(nest.id, registry_issue.id),
        json={"status": "SUCCESS"},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    updated_ids = {item["status_id"] for item in response.json()["data"]["updated"]}
    # INSURANCE_CHECK_DAGAGU가 잠금 해제되어야 함
    assert str(insurance.id) in updated_ids

    await db_session.refresh(insurance)
    assert insurance.status == ChecklistStatusEnum.TODO
