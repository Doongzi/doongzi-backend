import uuid

from fastapi import APIRouter, Depends, status

from app.core.dependencies import get_current_user_uuid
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
    _user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[NestAddressValidationData]:
    """
    Input:
        - payload (NestAddressValidationRequest): 다음 우편번호 팝업 선택 주소 및 상세 주소
        - _user_id (uuid.UUID): Authorization 헤더 access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[NestAddressValidationData]: 행정안전부 검증 완료된 주소 데이터

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): access token이 유효하지 않거나 UUID 형식이 아닌 경우
        NestAddressValidationException(400): 선택한 주소가 행정안전부 검색 결과와 불일치할 경우
        NestAddressDetailValidationException(400): 상세 주소(동/층/호)가 검증 결과에 없을 경우
        NestAddressProviderException(500): 행정안전부 API 호출 실패 시

    Description:
        인증된 사용자만 주소 검증을 요청할 수 있습니다.
        다음 우편번호 팝업에서 선택한 주소를 행정안전부 도로명주소 API로 검증하고,
        상세 주소(동/층/호)를 정규화하여 반환합니다.
    """
    validated_address = await validate_nest_address(payload)
    return BaseResponse(data=validated_address)
