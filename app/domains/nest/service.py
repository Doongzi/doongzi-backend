from dataclasses import asdict

import httpx

from app.core.config import get_settings
from app.domains.nest.schemas import (
    NestAddressValidationData,
    NestAddressValidationRequest,
)
from app.domains.nest.utils import NestJusoAddressValidator


async def validate_nest_address(
    payload: NestAddressValidationRequest,
    http_client: httpx.AsyncClient | None = None,
) -> NestAddressValidationData:
    """
    Input:
        payload (NestAddressValidationRequest): 다음 우편번호 팝업 선택 주소 및 상세 주소
        http_client (httpx.AsyncClient | None): 외부 주입용 HTTP 클라이언트 (테스트 시 사용)

    Output:
        NestAddressValidationData: 행정안전부 검증 완료된 주소 데이터

    Exception:
        NestAddressValidationException(400): 선택한 주소가 행정안전부 검색 결과와 불일치할 경우
        NestAddressDetailValidationException(400): 상세 주소(동/층/호)가 검증 결과에 없을 경우
        NestAddressProviderException(500): 행정안전부 API 호출 실패 시

    Description:
        행정안전부 도로명주소 API를 통해 선택된 주소를 검증하고,
        상세 주소(동/층/호)를 정규화하여 NestAddressValidationData로 반환합니다.
    """
    settings = get_settings()

    owns_client = http_client is None
    if http_client is None:
        http_client = httpx.AsyncClient()

    try:
        validator = NestJusoAddressValidator(
            http_client=http_client,
            search_api_key=settings.JUSO_API_KEY,
            detail_api_key=settings.JUSO_DETAIL_API_KEY,
        )
        validated_address = await validator.validate(
            selected_address=payload.selected_address,
            address_detail=payload.address_detail,
        )
        return NestAddressValidationData(**asdict(validated_address))
    finally:
        if owns_client:
            await http_client.aclose()
