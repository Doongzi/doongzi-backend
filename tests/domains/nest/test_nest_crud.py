import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import status
from httpx import ASGITransport, AsyncClient

from app.core.security import create_access_token
from app.db.session import get_db
from app.domains.nest.exceptions import (
    NestBuildingLedgerException,
    NestTypeItemNotFoundException,
)
from app.main import app
from app.models.enums import ContractTypeEnum, PropertyTypeEnum

_UNSET = object()  # scalar_one=None과 "미지정"을 구분하기 위한 센티넬


# ---------------------------------------------------------------------------
# 픽스처 (Redis 불필요한 단위 테스트용)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """단위 테스트용 HTTP 클라이언트 (Redis 의존성 없음)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

NEST_URL = "/api/v1/nests"
NOW = datetime(2026, 3, 23, 12, 0, 0, tzinfo=timezone.utc)


def _valid_create_payload(**overrides):
    payload = {
        "name": "test nest",
        "address_road": "Test road 123",
        "address_detail": "101-201",
        "contract_type": "WOLSE",
        "deposit": 50000000,
        "rent": 500000,
    }
    payload.update(overrides)
    return payload


class _FakePropertyType:
    """PropertyType ORM 모킹용."""

    def __init__(self, code: PropertyTypeEnum = PropertyTypeEnum.APARTMENT):
        self.id = 1
        self.code = code
        self.name = code.name_ko


class _FakeNest:
    """Nest ORM 모킹용."""

    def __init__(
        self,
        user_id: uuid.UUID | None = None,
        nest_id: uuid.UUID | None = None,
        property_type: PropertyTypeEnum = PropertyTypeEnum.APARTMENT,
    ):
        self.id = nest_id or uuid.uuid4()
        self.user_id = user_id or uuid.uuid4()
        self.type_id = 1
        self.property_type = _FakePropertyType(property_type)
        self.address_road = "서울특별시 강남구 테헤란로 123"
        self.address_detail = "101동 201호"
        self.name = "테스트 둥지"
        self.contract_type = ContractTypeEnum.WOLSE
        self.deposit = 50000000
        self.rent = 500000
        self.memo = "테스트"
        self.created_at = NOW
        self.updated_at = None


def _auth_headers(user_id: uuid.UUID | None = None) -> tuple[dict, uuid.UUID]:
    """인증 헤더 + user_id 반환."""
    uid = user_id or uuid.uuid4()
    token = create_access_token({"sub": str(uid)})
    return {"Authorization": f"Bearer {token}"}, uid


def _mock_db_with_scalars(nests: list | None = None, scalar_one: object = _UNSET):
    """DB mock 생성. scalars().all() → nests, scalar_one_or_none() → scalar_one."""
    mock_db = AsyncMock()

    if nests is not None:
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = nests
        mock_result = MagicMock()
        mock_result.scalars.return_value = mock_scalars
        mock_db.execute.return_value = mock_result

    if scalar_one is not _UNSET:
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = scalar_one
        mock_db.execute.return_value = mock_result

    async def _override():
        yield mock_db

    return _override, mock_db


# ---------------------------------------------------------------------------
# GET /api/v1/nests — 목록 조회
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_nests_returns_200(client: AsyncClient):
    """둥지 목록 조회 성공."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, _ = _mock_db_with_scalars(nests=[nest])
    app.dependency_overrides[get_db] = override

    resp = await client.get(NEST_URL, headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    body = resp.json()
    assert len(body["data"]) == 1
    assert body["data"][0]["name"] == "테스트 둥지"
    assert body["data"][0]["property_type"] == "APARTMENT"


@pytest.mark.asyncio
async def test_list_nests_empty(client: AsyncClient):
    """둥지가 없을 때 빈 배열 반환."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_with_scalars(nests=[])
    app.dependency_overrides[get_db] = override

    resp = await client.get(NEST_URL, headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["data"] == []


@pytest.mark.asyncio
async def test_list_nests_no_auth(client: AsyncClient):
    """인증 없이 목록 조회 시 401."""
    resp = await client.get(NEST_URL)
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# GET /api/v1/nests/{nest_id} — 상세 조회
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_nest_returns_200(client: AsyncClient):
    """둥지 상세 조회 성공."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, _ = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.get(f"{NEST_URL}/{nest.id}", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()["data"]
    assert data["id"] == str(nest.id)
    assert data["address_road"] == "서울특별시 강남구 테헤란로 123"
    assert data["deposit"] == 50000000


@pytest.mark.asyncio
async def test_get_nest_not_found(client: AsyncClient):
    """존재하지 않는 둥지 조회 시 404."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_with_scalars(scalar_one=None)
    app.dependency_overrides[get_db] = override

    fake_id = uuid.uuid4()
    resp = await client.get(f"{NEST_URL}/{fake_id}", headers=headers)

    assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_get_nest_forbidden(client: AsyncClient):
    """다른 사용자의 둥지 조회 시 403."""
    headers, _ = _auth_headers()
    other_user = uuid.uuid4()
    nest = _FakeNest(user_id=other_user)

    override, _ = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.get(f"{NEST_URL}/{nest.id}", headers=headers)

    assert resp.status_code == status.HTTP_403_FORBIDDEN


# ---------------------------------------------------------------------------
# PATCH /api/v1/nests/{nest_id} — 수정
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_nest_name(client: AsyncClient):
    """둥지 이름 수정 성공."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, mock_db = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json={"name": "수정된 둥지"},
    )

    assert resp.status_code == status.HTTP_200_OK
    assert nest.name == "수정된 둥지"
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_nest_deposit_and_rent(client: AsyncClient):
    """보증금/월세 수정."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, _ = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json={"deposit": 30000000, "rent": 300000},
    )

    assert resp.status_code == status.HTTP_200_OK
    assert nest.deposit == 30000000
    assert nest.rent == 300000


@pytest.mark.asyncio
async def test_update_nest_contract_type(client: AsyncClient):
    """contract_type 수정 성공."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, _ = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json={"contract_type": "JEONSE"},
    )

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["data"]["contract_type"] == "JEONSE"
    assert nest.contract_type == ContractTypeEnum.JEONSE


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["contract_type", "deposit", "rent"])
async def test_update_nest_rejects_null_required_fields(
    client: AsyncClient, field: str
):
    """명시적 null은 최종 상태 검증에서 400."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, mock_db = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json={field: None},
    )

    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    assert field in resp.json()["message"]
    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "invalid_field"),
    [
        ({"contract_type": "INVALID"}, "contract_type"),
        ({"contract_type": "BANJEONSE"}, "contract_type"),
        ({"deposit": -1}, "deposit"),
        ({"rent": -1}, "rent"),
    ],
)
async def test_update_nest_validation_errors(
    client: AsyncClient, payload: dict, invalid_field: str
):
    """스키마 레벨에서 걸리는 수정 요청은 422."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, mock_db = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json=payload,
    )

    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert any(item["field"] == invalid_field for item in resp.json()["data"])
    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_nest_property_type(client: AsyncClient):
    """주택유형 수동 교정."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    # property_type 변경 시 _get_property_type_id 호출됨 → scalar_one_or_none 2번
    mock_db = AsyncMock()
    call_count = 0

    def _make_result(val):
        r = MagicMock()
        r.scalar_one_or_none.return_value = val
        return r

    async def _side_effect(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _make_result(nest)  # select Nest
        return _make_result(2)  # select PropertyType.id

    mock_db.execute = AsyncMock(side_effect=_side_effect)

    async def _override():
        yield mock_db

    app.dependency_overrides[get_db] = _override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json={"property_type": "OFFICETEL"},
    )

    assert resp.status_code == status.HTTP_200_OK
    assert nest.type_id == 2


@pytest.mark.asyncio
async def test_update_nest_not_found(client: AsyncClient):
    """존재하지 않는 둥지 수정 시 404."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_with_scalars(scalar_one=None)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{uuid.uuid4()}",
        headers=headers,
        json={"name": "없는 둥지"},
    )

    assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_update_nest_forbidden(client: AsyncClient):
    """다른 사용자의 둥지 수정 시 403."""
    headers, _ = _auth_headers()
    nest = _FakeNest(user_id=uuid.uuid4())

    override, _ = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json={"name": "탈취 시도"},
    )

    assert resp.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_update_nest_empty_body(client: AsyncClient):
    """빈 body로 수정 시 변경 없이 200 (exclude_unset)."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, mock_db = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.patch(
        f"{NEST_URL}/{nest.id}",
        headers=headers,
        json={},
    )

    assert resp.status_code == status.HTTP_200_OK
    mock_db.commit.assert_awaited_once()


# ---------------------------------------------------------------------------
# DELETE /api/v1/nests/{nest_id} — 삭제
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_nest_returns_200(client: AsyncClient):
    """둥지 삭제 성공."""
    headers, uid = _auth_headers()
    nest = _FakeNest(user_id=uid)

    override, mock_db = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.delete(f"{NEST_URL}/{nest.id}", headers=headers)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.json()["data"] is None
    mock_db.delete.assert_awaited_once_with(nest)
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_nest_not_found(client: AsyncClient):
    """존재하지 않는 둥지 삭제 시 404."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_with_scalars(scalar_one=None)
    app.dependency_overrides[get_db] = override

    resp = await client.delete(f"{NEST_URL}/{uuid.uuid4()}", headers=headers)

    assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_delete_nest_forbidden(client: AsyncClient):
    """다른 사용자의 둥지 삭제 시 403."""
    headers, _ = _auth_headers()
    nest = _FakeNest(user_id=uuid.uuid4())

    override, _ = _mock_db_with_scalars(scalar_one=nest)
    app.dependency_overrides[get_db] = override

    resp = await client.delete(f"{NEST_URL}/{nest.id}", headers=headers)

    assert resp.status_code == status.HTTP_403_FORBIDDEN


# ---------------------------------------------------------------------------
# POST /api/v1/nests — 생성
# ---------------------------------------------------------------------------


def _mock_db_for_create(property_type: PropertyTypeEnum = PropertyTypeEnum.APARTMENT):
    """create_nest용 DB mock 생성.

    _get_property_type_id의 execute → scalar_one_or_none = 1 을 반환하고,
    flush side_effect로 id·created_at 세팅,
    refresh side_effect로 nest.property_type을 세팅합니다.

    SQLAlchemy column default(id, created_at)는 실제 DB flush 시에 적용되므로
    mock 환경에서는 flush side_effect로 직접 세팅해야 합니다.
    """
    mock_db = AsyncMock()

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = 1
    mock_db.execute.return_value = mock_result

    added_objects: list = []

    mock_db.add = MagicMock(side_effect=added_objects.append)

    async def _mock_flush():
        for obj in added_objects:
            if not getattr(obj, "id", None):
                obj.id = uuid.uuid4()
            if not getattr(obj, "created_at", None):
                obj.created_at = NOW

    mock_db.flush = AsyncMock(side_effect=_mock_flush)

    async def _mock_refresh(obj, attribute_names=None):
        obj.property_type = _FakePropertyType(property_type)

    mock_db.refresh.side_effect = _mock_refresh

    async def _override():
        yield mock_db

    return _override, mock_db


@pytest.mark.asyncio
async def test_create_nest_success(client: AsyncClient):
    """둥지 생성 성공 (201). 건축물대장 API·체크리스트 초기화·Celery dispatch 모킹."""
    headers, _ = _auth_headers()

    override, mock_db = _mock_db_for_create(PropertyTypeEnum.APARTMENT)
    app.dependency_overrides[get_db] = override

    with (
        patch(
            "app.domains.nest.service.fetch_and_resolve_property_type",
            new_callable=AsyncMock,
            return_value=(PropertyTypeEnum.APARTMENT, {"raw": "data"}),
        ),
        patch(
            "app.domains.nest.service.initialize_checklist_for_nest",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "app.domains.checklist.services.issuance_service.request_issuance",
            new_callable=AsyncMock,
        ),
    ):
        resp = await client.post(
            NEST_URL,
            headers=headers,
            json={
                "name": "새 둥지",
                "address_road": "서울특별시 강남구 테헤란로 123",
                "address_detail": "101동 201호",
                "contract_type": "WOLSE",
                "deposit": 50000000,
                "rent": 500000,
            },
        )

    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()["data"]
    assert data["name"] == "새 둥지"
    assert data["property_type"] == "APARTMENT"
    assert data["contract_type"] == "WOLSE"
    assert data["address_road"] == "서울특별시 강남구 테헤란로 123"
    assert data["deposit"] == 50000000
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_nest_accepts_zero_rent(client: AsyncClient):
    """0 월세를 명시적으로 넣은 전세 생성 성공."""
    headers, _ = _auth_headers()

    override, mock_db = _mock_db_for_create(PropertyTypeEnum.APARTMENT)
    app.dependency_overrides[get_db] = override

    with (
        patch(
            "app.domains.nest.service.fetch_and_resolve_property_type",
            new_callable=AsyncMock,
            return_value=(PropertyTypeEnum.APARTMENT, {"raw": "data"}),
        ),
        patch(
            "app.domains.nest.service.initialize_checklist_for_nest",
            new_callable=AsyncMock,
            return_value=[],
        ),
        patch(
            "app.domains.checklist.services.issuance_service.request_issuance",
            new_callable=AsyncMock,
        ),
    ):
        resp = await client.post(
            NEST_URL,
            headers=headers,
            json=_valid_create_payload(
                contract_type="JEONSE",
                deposit=100000000,
                rent=0,
            ),
        )

    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()["data"]
    assert data["contract_type"] == "JEONSE"
    assert data["deposit"] == 100000000
    assert data["rent"] == 0
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "invalid_field"),
    [
        (
            {
                "name": "test nest",
                "address_road": "Test road 123",
                "deposit": 50000000,
                "rent": 500000,
            },
            "contract_type",
        ),
        (
            {
                "name": "test nest",
                "address_road": "Test road 123",
                "contract_type": "WOLSE",
                "rent": 500000,
            },
            "deposit",
        ),
        (
            {
                "name": "test nest",
                "address_road": "Test road 123",
                "contract_type": "WOLSE",
                "deposit": 50000000,
            },
            "rent",
        ),
        (_valid_create_payload(contract_type="INVALID"), "contract_type"),
        (_valid_create_payload(contract_type="BANJEONSE"), "contract_type"),
        (_valid_create_payload(deposit=-1), "deposit"),
        (_valid_create_payload(rent=-1), "rent"),
    ],
)
async def test_create_nest_validation_errors(
    client: AsyncClient, payload: dict, invalid_field: str
):
    """생성 필수값/범위 오류는 422이고 외부 조회를 타지 않는다."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_for_create()
    app.dependency_overrides[get_db] = override

    with patch(
        "app.domains.nest.service.fetch_and_resolve_property_type",
        new_callable=AsyncMock,
    ) as mock_fetch:
        resp = await client.post(NEST_URL, headers=headers, json=payload)

    assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert any(item["field"] == invalid_field for item in resp.json()["data"])
    mock_fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_nest_building_ledger_failure(client: AsyncClient):
    """건축물대장 API 실패 시 500."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_for_create()
    app.dependency_overrides[get_db] = override

    with patch(
        "app.domains.nest.service.fetch_and_resolve_property_type",
        new_callable=AsyncMock,
        side_effect=NestBuildingLedgerException(),
    ):
        resp = await client.post(
            NEST_URL,
            headers=headers,
            json={
                "name": "새 둥지",
                "address_road": "서울특별시 강남구 테헤란로 123",
                "contract_type": "JEONSE",
                "deposit": 100000000,
                "rent": 0,
            },
        )

    assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


@pytest.mark.asyncio
async def test_create_nest_checklist_not_found(client: AsyncClient):
    """주택유형에 매핑된 체크리스트 항목 없을 시 404."""
    headers, _ = _auth_headers()

    override, _ = _mock_db_for_create()
    app.dependency_overrides[get_db] = override

    with (
        patch(
            "app.domains.nest.service.fetch_and_resolve_property_type",
            new_callable=AsyncMock,
            return_value=(PropertyTypeEnum.APARTMENT, {"raw": "data"}),
        ),
        patch(
            "app.domains.nest.service.initialize_checklist_for_nest",
            new_callable=AsyncMock,
            side_effect=NestTypeItemNotFoundException(),
        ),
    ):
        resp = await client.post(
            NEST_URL,
            headers=headers,
            json={
                "name": "새 둥지",
                "address_road": "서울특별시 강남구 테헤란로 123",
                "contract_type": "JEONSE",
                "deposit": 100000000,
                "rent": 0,
            },
        )

    assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_create_nest_no_auth(client: AsyncClient):
    """인증 없이 둥지 생성 시 401."""
    resp = await client.post(
        NEST_URL,
        json={
            "name": "새 둥지",
            "address_road": "서울특별시 강남구 테헤란로 123",
        },
    )

    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
