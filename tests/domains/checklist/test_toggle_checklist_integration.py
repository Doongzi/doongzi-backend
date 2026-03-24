from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.checklist import ChecklistItem, ChecklistStatus
from app.models.enums import PriorityEnum, PropertyTypeEnum, ProviderEnum, StageEnum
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
        name="테스트 둥지",
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


async def _create_checklist_status(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    title: str = "항목",
    is_checked: bool = False,
) -> ChecklistStatus:
    """
    Input:
        db_session (AsyncSession): 테스트 롤백용 비동기 DB 세션
        nest_id (uuid.UUID): 연결할 둥지 ID
        title (str): 체크리스트 항목 제목 (기본값: "항목")
        is_checked (bool): 체크 여부 (기본값: False)

    Output:
        ChecklistStatus: 저장된 ChecklistStatus ORM 객체

    Exception:
        없음

    Description:
        ChecklistItem과 ChecklistStatus를 실제 DB에 삽입합니다.
    """
    item = ChecklistItem(
        stage=StageEnum.PRE,
        title=title,
        content={"text": title},
        priority=PriorityEnum.REQUIRED,
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)

    status = ChecklistStatus(nest_id=nest_id, item_id=item.id, is_checked=is_checked)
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


def _url(nest_id: uuid.UUID, item_id: int) -> str:
    return f"/api/v1/nests/{nest_id}/checklist/{item_id}"


# ---------------------------------------------------------------------------
# 통합 테스트
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_toggle_checklist_integration_check(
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
        미체크 항목을 체크로 토글하면 200을 반환하고 DB에 반영되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    status = await _create_checklist_status(db_session, nest.id, is_checked=False)

    response = await client_with_db.patch(
        _url(nest.id, status.item_id),
        json={"is_checked": True},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["item_id"] == status.item_id
    assert data["is_checked"] is True

    await db_session.refresh(status)
    assert status.is_checked is True


@pytest.mark.asyncio
async def test_toggle_checklist_integration_uncheck(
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
        체크된 항목을 미체크로 토글하면 200을 반환하고 DB에 반영되는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)
    status = await _create_checklist_status(db_session, nest.id, is_checked=True)

    response = await client_with_db.patch(
        _url(nest.id, status.item_id),
        json={"is_checked": False},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 200
    assert response.json()["data"]["is_checked"] is False

    await db_session.refresh(status)
    assert status.is_checked is False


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
    status = await _create_checklist_status(db_session, nest.id)

    response = await client_with_db.patch(
        _url(nest.id, status.item_id),
        json={"is_checked": True},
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
        _url(uuid.uuid4(), 1),
        json={"is_checked": True},
        headers=_auth_headers(user.id),
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_toggle_checklist_integration_returns_404_for_nonexistent_item(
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
        존재하지 않는 item_id로 토글을 시도하면 404를 반환하는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest = await _create_nest(db_session, user.id)

    response = await client_with_db.patch(
        _url(nest.id, 999999),
        json={"is_checked": True},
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
        같은 item_id라도 다른 둥지에 속한 항목은 변경되지 않는지 확인합니다.
    """
    user = await _create_user(db_session)
    nest_a = await _create_nest(db_session, user.id)
    nest_b = await _create_nest(db_session, user.id)

    status_a = await _create_checklist_status(db_session, nest_a.id, is_checked=False)
    # nest_b에 동일 item_id를 가진 status 생성 (item은 별도)
    status_b = await _create_checklist_status(db_session, nest_b.id, is_checked=False)

    # nest_a의 항목만 토글
    await client_with_db.patch(
        _url(nest_a.id, status_a.item_id),
        json={"is_checked": True},
        headers=_auth_headers(user.id),
    )

    # nest_b의 항목은 변경되지 않아야 함
    await db_session.refresh(status_b)
    assert status_b.is_checked is False
