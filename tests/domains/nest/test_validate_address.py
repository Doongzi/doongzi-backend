from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import status
from httpx import AsyncClient

from app.core.security import create_access_token
from app.domains.nest.exceptions import NestAddressDetailValidationException
from app.domains.nest.schemas import NestAddressValidationData
from app.models.enums import PropertyTypeEnum

VALID_REQUEST = {
    "selectedAddress": {
        "address": "Some Road 123",
        "addressType": "R",
        "zonecode": "12345",
        "roadAddress": "Some Road 123",
    },
    "addressDetail": "201호",
}


def _validated_data() -> NestAddressValidationData:
    return NestAddressValidationData(
        road_address="Some Road 123",
        jibun_address="Some Jibun 456",
        zonecode="12345",
        building_name="Sample Building",
        address_detail="2층 201호",
        full_address="Some Road 123 2층 201호",
        detail_validated=True,
        dong=None,
        floor="2층",
        ho="201호",
        adm_cd="1111111111",
        rn_mgt_sn="222222222222",
        udrt_yn="0",
        buld_mnnm="123",
        buld_slno="0",
        bd_mgt_sn="1111111111111111111111111",
        property_type=PropertyTypeEnum.APARTMENT,
        property_type_reason="SINGLE_RESIDENTIAL_MATCH",
        property_type_candidates=[PropertyTypeEnum.APARTMENT],
    )


def _auth_headers() -> dict[str, str]:
    access_token = create_access_token({"sub": str(uuid.uuid4())})
    return {"Authorization": f"Bearer {access_token}"}


@pytest.mark.asyncio
async def test_validate_nest_address_returns_200(client: AsyncClient) -> None:
    expected = _validated_data()

    with patch(
        "app.domains.nest.router.validate_nest_address",
        new_callable=AsyncMock,
    ) as mock_validate:
        mock_validate.return_value = expected

        response = await client.post(
            "/api/v1/nests/validate-address",
            json=VALID_REQUEST,
            headers=_auth_headers(),
        )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["message"] == "OK"
    assert response.json()["data"] == expected.model_dump()
    mock_validate.assert_awaited_once()
    payload = mock_validate.await_args.args[0]
    assert payload.selected_address.road_address == "Some Road 123"
    assert payload.address_detail == "201호"


@pytest.mark.asyncio
async def test_validate_nest_address_returns_400_for_detail_error(
    client: AsyncClient,
) -> None:
    with patch(
        "app.domains.nest.router.validate_nest_address",
        new_callable=AsyncMock,
    ) as mock_validate:
        mock_validate.side_effect = NestAddressDetailValidationException(
            "상세 주소 검증에 실패했습니다."
        )

        response = await client.post(
            "/api/v1/nests/validate-address",
            json=VALID_REQUEST,
            headers=_auth_headers(),
        )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {
        "status": status.HTTP_400_BAD_REQUEST,
        "message": "상세 주소 검증에 실패했습니다.",
        "data": None,
    }


@pytest.mark.asyncio
async def test_validate_nest_address_returns_401_without_auth_header(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/v1/nests/validate-address",
        json=VALID_REQUEST,
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["status"] == status.HTTP_401_UNAUTHORIZED
    assert response.json()["data"] is None


@pytest.mark.asyncio
async def test_validate_nest_address_returns_422_for_invalid_payload(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/v1/nests/validate-address",
        json={"addressDetail": "201호"},
        headers=_auth_headers(),
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert response.json()["status"] == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert response.json()["data"][0]["field"] == "selectedAddress"
