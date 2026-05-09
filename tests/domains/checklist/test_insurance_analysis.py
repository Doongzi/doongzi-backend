"""보증보험 가입 가능 여부 판정 API 단위 테스트.

테스트 실행 법 :
 make up         
docker compose --env-file .env.local \
    -f deploy/docker-compose.yml -f deploy/docker-compose.local.yml \
    exec app pytest tests/domains/checklist/test_insurance_analysis.py -v

"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.domains.checklist.exceptions import (
    InsuranceCooldownException,
    InsuranceUserRateLimitException,
)
from app.domains.checklist.schemas import (
    IneligibleReasonData,
    InsuranceAnalysisData,
    InsuranceAnalysisDetail,
)
from app.models.enums import InsuranceStatusEnum
from app.domains.nest.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

_SERVICE_PATH = (
    "app.domains.checklist.routers.insurance_router.analyze_insurance_eligibility"
)


def _auth_headers(user_id: uuid.UUID | None = None) -> dict[str, str]:
    """테스트용 access token을 생성하여 Authorization 헤더로 반환합니다."""
    token = create_access_token({"sub": str(user_id or uuid.uuid4())})
    return {"Authorization": f"Bearer {token}"}


def _url(nest_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/analysis/insurance"


def _fake_insurance_data(
    status: InsuranceStatusEnum = InsuranceStatusEnum.ELIGIBLE,
    eligible: bool | None = True,
    reasons: list[IneligibleReasonData] | None = None,
    warnings: list[str] | None = None,
) -> InsuranceAnalysisData:
    """테스트용 InsuranceAnalysisData를 생성합니다."""
    return InsuranceAnalysisData(
        status=status,
        eligible=eligible,
        ineligible_reasons=reasons or [],
        warnings=warnings or [],
        analysis=InsuranceAnalysisDetail(
            deposit=300_000_000,
            estimated_price=500_000_000,
            region="수도권",
            deposit_limit=700_000_000,
            prior_lien_total=100_000_000,
            prior_lien_ratio=20.0,
            collateral_ratio=80.0,
            is_violation_building=False,
            has_ocr_data=True,
            has_rights_infringement=False,
            rights_infringement_details=[],
        ),
    )


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_insurance_returns_200_eligible(client: AsyncClient) -> None:
    """가입 가능한 경우 status=ELIGIBLE, eligible=true를 반환합니다."""
    nest_id = uuid.uuid4()
    fake_result = _fake_insurance_data(
        status=InsuranceStatusEnum.ELIGIBLE,
        eligible=True,
    )

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "ELIGIBLE"
    assert data["eligible"] is True
    assert data["ineligible_reasons"] == []
    assert data["warnings"] == []


@pytest.mark.asyncio
async def test_insurance_returns_200_ineligible(client: AsyncClient) -> None:
    """가입 불가능한 경우 status=INELIGIBLE, eligible=false와 사유를 반환합니다."""
    nest_id = uuid.uuid4()
    reasons = [
        IneligibleReasonData(
            code="COLLATERAL_RATIO_EXCEEDED",
            message="담보인정비율(95.0%)이 90%를 초과합니다.",
        )
    ]
    fake_result = _fake_insurance_data(
        status=InsuranceStatusEnum.INELIGIBLE,
        eligible=False,
        reasons=reasons,
    )

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "INELIGIBLE"
    assert data["eligible"] is False
    assert len(data["ineligible_reasons"]) == 1
    assert data["ineligible_reasons"][0]["code"] == "COLLATERAL_RATIO_EXCEEDED"


@pytest.mark.asyncio
async def test_insurance_returns_200_pending(client: AsyncClient) -> None:
    """시세/OCR 부재 시 status=PENDING, eligible=null과 warnings를 반환합니다."""
    nest_id = uuid.uuid4()
    fake_result = _fake_insurance_data(
        status=InsuranceStatusEnum.PENDING,
        eligible=None,
        warnings=[
            "시세 정보가 없어 담보인정비율 및 선순위채권비율 검증이 완료되지 않았습니다."
        ],
    )

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "PENDING"
    assert data["eligible"] is None
    assert len(data["warnings"]) == 1


@pytest.mark.asyncio
async def test_insurance_with_senior_claim_amount(client: AsyncClient) -> None:
    """선순위 임차인 보증금을 포함한 요청이 정상 처리됩니다."""
    nest_id = uuid.uuid4()
    fake_result = _fake_insurance_data(
        status=InsuranceStatusEnum.ELIGIBLE,
        eligible=True,
    )

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={"senior_claim_amount": 50_000_000},
        )

    assert response.status_code == 200
    # await_args.kwargs를 명시적으로 사용하여 positional 호출 변경에도 안전하게 검증
    call_kwargs = mock_svc.await_args.kwargs
    assert call_kwargs["senior_claim_amount"] == 50_000_000


# ---------------------------------------------------------------------------
# 에러 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_insurance_returns_401_without_token(client: AsyncClient) -> None:
    """Authorization 헤더 없이 요청하면 401을 반환합니다."""
    response = await client.post(_url(uuid.uuid4()), json={})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_insurance_returns_404_when_nest_not_found(client: AsyncClient) -> None:
    """둥지를 찾을 수 없을 때 404를 반환합니다."""
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestNotFoundException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_insurance_returns_403_when_permission_denied(
    client: AsyncClient,
) -> None:
    """권한이 없을 때 403을 반환합니다."""
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestPermissionException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_insurance_returns_422_for_negative_amount(client: AsyncClient) -> None:
    """음수 금액을 전달하면 422를 반환합니다."""
    response = await client.post(
        _url(uuid.uuid4()),
        headers=_auth_headers(),
        json={"senior_claim_amount": -1000},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_insurance_returns_429_on_nest_cooldown(client: AsyncClient) -> None:
    """같은 둥지에 30분 내 재요청 시 429를 반환합니다."""
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = InsuranceCooldownException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 429
    assert "잠시 후 다시 시도" in response.json()["message"]


@pytest.mark.asyncio
async def test_insurance_returns_429_on_user_rate_limit(client: AsyncClient) -> None:
    """유저의 시간당 요청 횟수 초과 시 429를 반환합니다."""
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = InsuranceUserRateLimitException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 429
    assert "10회" in response.json()["message"]
