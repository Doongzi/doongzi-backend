"""보증보험 가입 가능 여부 판정 통합 테스트 (E2E)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_http_client
from app.core.security import create_access_token
from app.main import app
from app.models.analysis import File
from app.models.enums import (
    ContractTypeEnum,
    DocumentTypeEnum,
    PropertyTypeEnum,
    ProviderEnum,
)
from app.models.nest import Nest, PropertyType
from app.models.user import User


# ---------------------------------------------------------------------------
# 픽스처
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _skip_external_price() -> Iterator[None]:
    """시세 외부 API 호출을 차단한다.

    이 모듈의 E2E 테스트는 '시세 미조회' 상태(PENDING 등)를 검증하므로
    http_client=None을 주입해 시세 조회 경로를 결정적으로 스킵한다.
    실제 외부 API에 의존하면 외부 응답 유무에 따라 PENDING이 ELIGIBLE로
    뒤집혀 테스트가 비결정적으로 실패한다.
    """
    app.dependency_overrides[get_http_client] = lambda: None
    yield
    app.dependency_overrides.pop(get_http_client, None)


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(db_session: AsyncSession) -> User:
    """테스트용 사용자를 생성합니다."""
    suffix = uuid.uuid4().hex[:8]
    user = User(
        email=f"insurance_test_{suffix}@example.com",
        nickname=f"보험테스터{suffix}",
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_property_type(
    db_session: AsyncSession,
    code: PropertyTypeEnum = PropertyTypeEnum.APARTMENT,
) -> PropertyType:
    """테스트용 주택 유형을 생성합니다."""
    pt = PropertyType(code=code, name=code.value)
    db_session.add(pt)
    await db_session.commit()
    await db_session.refresh(pt)
    return pt


async def _create_nest(
    db_session: AsyncSession,
    user_id: uuid.UUID,
    type_id: int,
    address: str = "서울특별시 강남구 테헤란로 1",
    deposit: int = 300_000_000,
) -> Nest:
    """테스트용 둥지를 생성합니다."""
    nest = Nest(
        user_id=user_id,
        type_id=type_id,
        address_road=address,
        contract_type=ContractTypeEnum.JEONSE,
        deposit=deposit,
        rent=0,
        name="보험테스트 둥지",
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


async def _create_registry_file(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    ocr_text: dict | None = None,
) -> File:
    """테스트용 등기부등본 파일을 생성합니다."""
    file = File(
        nest_id=nest_id,
        document_type=DocumentTypeEnum.REGISTRY,
        s3_url="https://test-bucket.s3.amazonaws.com/test.pdf",
        ocr_text=ocr_text,
    )
    db_session.add(file)
    await db_session.commit()
    await db_session.refresh(file)
    return file


def _auth_headers(user_id: uuid.UUID) -> dict[str, str]:
    """테스트용 Authorization 헤더를 생성합니다."""
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


def _url(nest_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/analysis/insurance"


def _make_ocr_data(
    mortgage_amounts: list[int] | None = None,
    rights_infringements: list[str] | None = None,
) -> dict:
    """테스트용 OCR 데이터를 생성합니다."""
    rows = []

    # 근저당권 데이터
    for amount in mortgage_amounts or []:
        rows.append(
            {
                "row_status": "active",
                "data": {
                    "등기목적": {"text_active": "근저당권설정"},
                    "권리자 및 기타사항": {"text_active": f"채권최고액 금{amount:,}원"},
                },
            }
        )

    # 권리침해 데이터
    for infringement in rights_infringements or []:
        rows.append(
            {
                "row_status": "active",
                "data": {"등기목적": {"text_active": infringement}},
            }
        )

    return {
        "sections": [
            {"section": {"name": "표제부"}},
            {"section": {"name": "갑구(소유권에 관한 사항)"}},
            {
                "section": {"name": "을구(소유권 이외의 권리에 관한 사항)"},
                "rows": rows,
            },
        ]
    }


# ---------------------------------------------------------------------------
# E2E 테스트: 가입 가능 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_insurance_pending_when_no_price(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """시세 미조회 시 status=PENDING, eligible=None, warnings 포함."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="서울특별시 강남구 테헤란로 1",
        deposit=500_000_000,  # 5억
    )
    await _create_registry_file(
        db_session,
        nest.id,
        ocr_text=_make_ocr_data(mortgage_amounts=[100_000_000]),  # 근저당 1억
    )

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    # 시세가 없으므로 PENDING 상태
    assert data["status"] == "PENDING"
    assert data["eligible"] is None
    assert data["ineligible_reasons"] == []
    assert len(data["warnings"]) >= 1
    assert any("시세" in w for w in data["warnings"])
    # 기본 분석 데이터는 정상
    assert data["analysis"]["region"] == "수도권"
    assert data["analysis"]["deposit"] == 500_000_000
    assert data["analysis"]["deposit_limit"] == 700_000_000
    assert data["analysis"]["prior_lien_total"] == 100_000_000
    assert data["analysis"]["has_ocr_data"] is True


@pytest.mark.asyncio
async def test_insurance_pending_other_region_no_price(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """기타 지역, 시세 미조회 시 status=PENDING."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="부산광역시 해운대구 해운대로 1",
        deposit=400_000_000,  # 4억
    )
    await _create_registry_file(db_session, nest.id, ocr_text=_make_ocr_data())

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "PENDING"
    assert data["eligible"] is None
    assert data["analysis"]["region"] == "기타"
    assert data["analysis"]["deposit_limit"] == 500_000_000


# ---------------------------------------------------------------------------
# E2E 테스트: 가입 불가 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_insurance_ineligible_deposit_exceeded_metropolitan(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """수도권 보증금 7억 초과 → status=INELIGIBLE."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="경기도 성남시 분당구 판교로 1",
        deposit=800_000_000,  # 8억 (한도 7억 초과)
    )
    await _create_registry_file(db_session, nest.id, ocr_text=_make_ocr_data())

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "INELIGIBLE"
    assert data["eligible"] is False
    assert len(data["ineligible_reasons"]) == 1
    assert data["ineligible_reasons"][0]["code"] == "DEPOSIT_LIMIT_EXCEEDED"


@pytest.mark.asyncio
async def test_insurance_ineligible_deposit_exceeded_other(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """기타 지역 보증금 5억 초과 → status=INELIGIBLE."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="대전광역시 유성구 대학로 1",
        deposit=600_000_000,  # 6억 (한도 5억 초과)
    )
    await _create_registry_file(db_session, nest.id, ocr_text=_make_ocr_data())

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "INELIGIBLE"
    assert data["eligible"] is False
    assert any(
        r["code"] == "DEPOSIT_LIMIT_EXCEEDED" for r in data["ineligible_reasons"]
    )


@pytest.mark.asyncio
async def test_insurance_ineligible_rights_infringement(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """권리침해(압류) 있음 → status=INELIGIBLE."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="서울특별시 마포구 마포대로 1",
        deposit=300_000_000,
    )
    await _create_registry_file(
        db_session,
        nest.id,
        ocr_text=_make_ocr_data(rights_infringements=["압류"]),
    )

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "INELIGIBLE"
    assert data["eligible"] is False
    assert any(r["code"] == "RIGHTS_INFRINGEMENT" for r in data["ineligible_reasons"])
    assert data["analysis"]["has_rights_infringement"] is True
    assert "압류" in data["analysis"]["rights_infringement_details"]


@pytest.mark.asyncio
async def test_insurance_ineligible_multiple_reasons(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """보증금 초과 + 권리침해 → status=INELIGIBLE, 복수 사유."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="서울특별시 강남구 역삼로 1",
        deposit=900_000_000,  # 9억 (한도 초과)
    )
    await _create_registry_file(
        db_session,
        nest.id,
        ocr_text=_make_ocr_data(rights_infringements=["가압류", "경매"]),
    )

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "INELIGIBLE"
    assert data["eligible"] is False
    codes = [r["code"] for r in data["ineligible_reasons"]]
    assert "DEPOSIT_LIMIT_EXCEEDED" in codes
    assert "RIGHTS_INFRINGEMENT" in codes


# ---------------------------------------------------------------------------
# E2E 테스트: 선순위 임차인 보증금 (다가구)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_insurance_with_senior_claim_amount(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """선순위 임차인 보증금이 선순위채권 합계에 포함됩니다."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session, PropertyTypeEnum.DAGAGU)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="서울특별시 은평구 은평로 1",
        deposit=200_000_000,
    )
    await _create_registry_file(
        db_session,
        nest.id,
        ocr_text=_make_ocr_data(mortgage_amounts=[50_000_000]),  # 근저당 5천
    )

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={"senior_claim_amount": 30_000_000},  # 선순위 임차인 3천
    )

    assert response.status_code == 200
    data = response.json()["data"]
    # 선순위채권 = 근저당(5천) + 선순위임차인(3천) = 8천만원
    assert data["analysis"]["prior_lien_total"] == 80_000_000
    # 시세 없으므로 PENDING
    assert data["status"] == "PENDING"


# ---------------------------------------------------------------------------
# E2E 테스트: OCR 데이터 없는 경우
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_insurance_pending_without_ocr_data(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """OCR 데이터 없으면 status=PENDING, 권리관계 검증 불가 경고."""
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(
        db_session,
        user.id,
        pt.id,
        address="인천광역시 연수구 센트럴로 1",
        deposit=400_000_000,
    )
    # File 없이 테스트

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    # OCR 없으므로 PENDING (권리관계 검증 불가)
    assert data["status"] == "PENDING"
    assert data["eligible"] is None
    assert data["analysis"]["prior_lien_total"] == 0
    assert data["analysis"]["has_ocr_data"] is False
    assert data["analysis"]["has_rights_infringement"] is False
    # 경고 메시지 확인
    assert len(data["warnings"]) >= 1
    assert any("OCR" in w or "등기부등본" in w for w in data["warnings"])


# ---------------------------------------------------------------------------
# E2E 테스트: 에러 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_insurance_returns_404_nonexistent_nest(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """존재하지 않는 둥지 → 404."""
    user = await _create_user(db_session)

    response = await client_with_db.post(
        _url(uuid.uuid4()),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_insurance_returns_403_not_owner(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """둥지 소유자가 아닌 사용자 → 403."""
    owner = await _create_user(db_session)
    other = await _create_user(db_session)
    pt = await _create_property_type(db_session)
    nest = await _create_nest(db_session, owner.id, pt.id)

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(other.id),
        json={},
    )

    assert response.status_code == 403
