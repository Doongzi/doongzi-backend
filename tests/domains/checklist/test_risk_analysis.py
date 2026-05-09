"""깡통전세 위험도 분석 API 단위 테스트.

서비스 레이어를 모킹하여 라우터 동작을 검증합니다.

테스트 실행 법 : 
```
make up
docker compose --env-file .env.local \
  -f deploy/docker-compose.yml -f deploy/docker-compose.local.yml \
  exec app pytest tests/domains/checklist/test_risk_analysis.py -v
```
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

from app.core.security import create_access_token
from app.domains.checklist.exceptions import (
    MissingExclusiveAreaException,
    PriceNotFoundException,
    RiskCooldownException,
    RiskUserRateLimitException,
)
from app.domains.checklist.schemas import (
    RiskAnalysisData,
    RiskInputsData,
    RiskThresholdData,
)
from app.domains.nest.exceptions import (
    NestNotFoundException,
    NestPermissionException,
)
from app.models.enums import RiskLevelEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

_SERVICE_PATH = "app.domains.checklist.routers.risk_router.analyze_underwater_risk"


def _auth_headers(user_id: uuid.UUID | None = None) -> dict[str, str]:
    """테스트용 access token을 생성하여 Authorization 헤더로 반환합니다."""
    token = create_access_token({"sub": str(user_id or uuid.uuid4())})
    return {"Authorization": f"Bearer {token}"}


def _url(nest_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/analysis/risk"


def _fake_risk_analysis_data(
    risk_level: RiskLevelEnum = RiskLevelEnum.SAFE,
    risk_ratio: float = 0.6,
    gap_ratio: float = 40.0,
    include_threshold: bool = False,
) -> RiskAnalysisData:
    """테스트용 RiskAnalysisData를 생성합니다."""
    inputs = RiskInputsData(
        deposit=300000000,
        exclusive_area=84.5,
        estimated_price=500000000,
        price_source="rtech",
        price_rank=2,
        senior_claim_amount=None,
    )

    threshold = None
    if include_threshold:
        threshold = RiskThresholdData(
            safe_threshold=50000000,
            caution_threshold=100000000,
            danger_threshold=150000000,
            message="선순위채권이 50,000,000원 이하면 안전합니다.",
        )

    return RiskAnalysisData(
        inputs=inputs,
        risk_ratio=risk_ratio,
        gap_ratio=gap_ratio,
        risk_level=risk_level,
        risk_description=f"보증금이 시세의 {risk_ratio * 100:.1f}%입니다.",
        insurance_eligible=None,
        insurance_ineligible_reasons=None,
        threshold=threshold,
        formula="(선순위채권 + 보증금) / 시세",
    )


# ---------------------------------------------------------------------------
# 성공 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_analyze_risk_returns_200_safe(client: AsyncClient) -> None:
    """
    Description:
        정상적으로 SAFE 등급을 반환하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    fake_result = _fake_risk_analysis_data(RiskLevelEnum.SAFE, 0.6)

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["risk_level"] == "SAFE"
    assert data["risk_ratio"] == 0.6
    mock_svc.assert_awaited_once()


@pytest.mark.asyncio
async def test_analyze_risk_returns_200_critical(client: AsyncClient) -> None:
    """
    Description:
        깡통전세(CRITICAL) 등급을 반환하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    fake_result = _fake_risk_analysis_data(RiskLevelEnum.CRITICAL, 1.2, -20.0)

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["risk_level"] == "CRITICAL"
    assert data["risk_ratio"] == 1.2
    assert data["gap_ratio"] == -20.0


@pytest.mark.asyncio
async def test_analyze_risk_with_senior_claim_amount(client: AsyncClient) -> None:
    """
    Description:
        선순위채권 금액을 포함한 요청이 정상 처리되는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    user_id = uuid.uuid4()
    fake_result = _fake_risk_analysis_data(RiskLevelEnum.CAUTION, 0.75)

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(user_id),
            json={"senior_claim_amount": 50000000},
        )

    assert response.status_code == 200
    # 서비스 호출 인자 확인
    _, kwargs = mock_svc.await_args
    assert kwargs["senior_claim_amount"] == 50000000


@pytest.mark.asyncio
async def test_analyze_risk_with_threshold_for_dagagu(client: AsyncClient) -> None:
    """
    Description:
        다가구 주택 + 선순위채권 미입력 시 threshold가 포함되는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    fake_result = _fake_risk_analysis_data(
        RiskLevelEnum.SAFE, 0.5, 50.0, include_threshold=True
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
    assert data["threshold"] is not None
    assert data["threshold"]["safe_threshold"] == 50000000


@pytest.mark.asyncio
async def test_analyze_risk_passes_correct_ids_to_service(client: AsyncClient) -> None:
    """
    Description:
        라우터가 nestId와 user_id를 올바르게 서비스에 전달하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    user_id = uuid.uuid4()
    fake_result = _fake_risk_analysis_data()

    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.return_value = fake_result
        await client.post(
            _url(nest_id),
            headers=_auth_headers(user_id),
            json={},
        )

    _, kwargs = mock_svc.await_args
    assert kwargs["nest_id"] == nest_id
    assert kwargs["user_id"] == user_id


# ---------------------------------------------------------------------------
# 에러 케이스
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_analyze_risk_returns_401_without_token(client: AsyncClient) -> None:
    """
    Description:
        Authorization 헤더 없이 요청하면 401을 반환하는지 확인합니다.
    """
    response = await client.post(_url(uuid.uuid4()), json={})

    assert response.status_code == 401
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_analyze_risk_returns_404_when_nest_not_found(
    client: AsyncClient,
) -> None:
    """
    Description:
        둥지를 찾을 수 없을 때 404를 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestNotFoundException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 404
    assert "둥지를 찾을 수 없습니다" in response.json()["message"]


@pytest.mark.asyncio
async def test_analyze_risk_returns_403_when_permission_denied(
    client: AsyncClient,
) -> None:
    """
    Description:
        권한이 없을 때 403을 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = NestPermissionException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 403
    assert "권한이 없습니다" in response.json()["message"]


@pytest.mark.asyncio
async def test_analyze_risk_returns_404_when_price_not_found(
    client: AsyncClient,
) -> None:
    """
    Description:
        시세를 조회할 수 없을 때 404를 반환하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = PriceNotFoundException(nest_id)
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 404
    assert "시세를 조회할 수 없습니다" in response.json()["message"]


@pytest.mark.asyncio
async def test_analyze_risk_returns_400_when_exclusive_area_missing(
    client: AsyncClient,
) -> None:
    """
    Description:
        전용면적이 누락되었을 때 400을 반환하는지 확인합니다.
    """
    nest_id = uuid.uuid4()
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = MissingExclusiveAreaException(nest_id)
        response = await client.post(
            _url(nest_id),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 400
    assert "전용면적" in response.json()["message"]


@pytest.mark.asyncio
async def test_analyze_risk_returns_422_for_invalid_senior_claim_amount(
    client: AsyncClient,
) -> None:
    """
    Description:
        음수 선순위채권 금액을 전달하면 422를 반환하는지 확인합니다.
    """
    response = await client.post(
        _url(uuid.uuid4()),
        headers=_auth_headers(),
        json={"senior_claim_amount": -1000000},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_analyze_risk_returns_429_on_nest_cooldown(client: AsyncClient) -> None:
    """
    Description:
        같은 둥지에 30분 내 재요청 시 429를 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = RiskCooldownException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 429
    assert "잠시 후 다시 시도" in response.json()["message"]


@pytest.mark.asyncio
async def test_analyze_risk_returns_429_on_user_rate_limit(client: AsyncClient) -> None:
    """
    Description:
        유저의 시간당 요청 횟수 초과 시 429를 반환하는지 확인합니다.
    """
    with patch(_SERVICE_PATH, new_callable=AsyncMock) as mock_svc:
        mock_svc.side_effect = RiskUserRateLimitException()
        response = await client.post(
            _url(uuid.uuid4()),
            headers=_auth_headers(),
            json={},
        )

    assert response.status_code == 429
    assert "10회" in response.json()["message"]
