from fastapi import APIRouter, status

from app.core.schemas import BaseResponse
from app.domains.nest.schemas import (
    NestAddressValidationData,
    NestAddressValidationRequest,
)
from app.domains.nest.service import validate_nest_address

router = APIRouter()


@router.post(
    "/validate-address",
    response_model=BaseResponse[NestAddressValidationData],
    status_code=status.HTTP_200_OK,
)
async def validate_nest_address_endpoint(
    payload: NestAddressValidationRequest,
) -> BaseResponse[NestAddressValidationData]:
    """
    Input:
        - payload (NestAddressValidationRequest): 다음 우편번호 팝업 선택 주소 및 상세 주소

    Output:
        BaseResponse[NestAddressValidationData]: 행정안전부 검증 완료된 주소 데이터

    Exception:
        NestAddressValidationException(400): 선택한 주소가 행정안전부 검색 결과와 불일치할 경우
        NestAddressDetailValidationException(400): 상세 주소(동/층/호)가 검증 결과에 없을 경우
        NestAddressProviderException(500): 행정안전부 API 호출 실패 시

    Description:
        다음 우편번호 팝업에서 선택한 주소를 행정안전부 도로명주소 API로 검증하고,
        상세 주소(동/층/호)를 정규화하여 반환합니다.
    """
    validated_address = await validate_nest_address(payload)
    return BaseResponse(data=validated_address)
