"""둥지 중복 주소 검증 통합 테스트 — TD-270.

실제 DB를 사용하여 (user_id, address_road, address_detail) 조합의
중복 검증 SQL 조건이 올바르게 동작하는지 확인합니다.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.enums import ProviderEnum
from app.models.user import User


NEST_URL = "/api/v1/nests"


async def _create_user(db_session: AsyncSession) -> User:
    """테스트용 User를 DB에 생성하고 반환합니다."""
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


def _auth_headers(user_id: uuid.UUID) -> dict:
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


def _payload(address_road: str, address_detail: str | None = "101동 201호", **kwargs):
    base = {
        "name": "테스트 둥지",
        "address_road": address_road,
        "property_type": "APARTMENT",
        "contract_type": "JEONSE",
        "deposit": 100000000,
        "rent": 0,
    }
    if address_detail is not None:
        base["address_detail"] = address_detail
    base.update(kwargs)
    return base


# ---------------------------------------------------------------------------
# 통합 테스트
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestNestDuplicateAddress:
    """둥지 중복 주소 검증 통합 테스트."""

    @pytest.mark.asyncio
    async def test_duplicate_road_and_detail_returns_409(
        self, client_with_db: AsyncClient, db_session: AsyncSession
    ):
        """동일 사용자가 같은 도로명 + 상세 주소로 둥지를 두 번 생성하면 409."""
        user = await _create_user(db_session)
        headers = _auth_headers(user.id)

        first = await client_with_db.post(
            NEST_URL,
            headers=headers,
            json=_payload("서울특별시 강남구 테헤란로 1", "101동 201호"),
        )
        assert first.status_code == status.HTTP_201_CREATED

        second = await client_with_db.post(
            NEST_URL,
            headers=headers,
            json=_payload("서울특별시 강남구 테헤란로 1", "101동 201호"),
        )
        assert second.status_code == status.HTTP_409_CONFLICT

    @pytest.mark.asyncio
    async def test_duplicate_road_null_detail_returns_409(
        self, client_with_db: AsyncClient, db_session: AsyncSession
    ):
        """address_detail이 None인 둥지도 중복 검증이 우회되지 않는다 (NULL = NULL 버그 방어)."""
        user = await _create_user(db_session)
        headers = _auth_headers(user.id)

        first = await client_with_db.post(
            NEST_URL,
            headers=headers,
            json=_payload("서울특별시 강남구 테헤란로 2", address_detail=None),
        )
        assert first.status_code == status.HTTP_201_CREATED

        second = await client_with_db.post(
            NEST_URL,
            headers=headers,
            json=_payload("서울특별시 강남구 테헤란로 2", address_detail=None),
        )
        assert second.status_code == status.HTTP_409_CONFLICT

    @pytest.mark.asyncio
    async def test_same_road_different_detail_returns_201(
        self, client_with_db: AsyncClient, db_session: AsyncSession
    ):
        """같은 도로명 주소라도 상세 주소가 다르면 생성 성공."""
        user = await _create_user(db_session)
        headers = _auth_headers(user.id)

        first = await client_with_db.post(
            NEST_URL,
            headers=headers,
            json=_payload("서울특별시 강남구 테헤란로 3", "101동 201호"),
        )
        assert first.status_code == status.HTTP_201_CREATED

        second = await client_with_db.post(
            NEST_URL,
            headers=headers,
            json=_payload("서울특별시 강남구 테헤란로 3", "102동 301호"),
        )
        assert second.status_code == status.HTTP_201_CREATED

    @pytest.mark.asyncio
    async def test_different_user_same_address_returns_201(
        self, client_with_db: AsyncClient, db_session: AsyncSession
    ):
        """다른 사용자는 동일 주소로 둥지를 생성할 수 있다."""
        user_a = await _create_user(db_session)
        user_b = await _create_user(db_session)

        first = await client_with_db.post(
            NEST_URL,
            headers=_auth_headers(user_a.id),
            json=_payload("서울특별시 강남구 테헤란로 4", "101동 201호"),
        )
        assert first.status_code == status.HTTP_201_CREATED

        second = await client_with_db.post(
            NEST_URL,
            headers=_auth_headers(user_b.id),
            json=_payload("서울특별시 강남구 테헤란로 4", "101동 201호"),
        )
        assert second.status_code == status.HTTP_201_CREATED
