from dataclasses import asdict
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domains.nest.exceptions import (
    NestChecklistAlreadyInitializedException,
    NestTypeItemNotFoundException,
)
from app.domains.nest.schemas import (
    NestAddressValidationData,
    NestAddressValidationRequest,
)
from app.domains.nest.utils import NestJusoAddressValidator
from app.models.checklist import ChecklistStatus
from app.models.nest import TypeItemMapping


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
    if owns_client:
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


async def initialize_checklist_for_nest(
    db: AsyncSession,
    nest_id: uuid.UUID,
    type_id: int,
) -> list[ChecklistStatus]:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 체크리스트를 초기화할 둥지 ID
        type_id (int): 주택 유형 ID

    Output:
        list[ChecklistStatus]: 생성된 ChecklistStatus 목록

    Exception:
        NestChecklistAlreadyInitializedException(409): 해당 둥지에 체크리스트가 이미 존재할 경우
        NestTypeItemNotFoundException(404): 해당 주택 유형에 매핑된 항목이 없을 경우

    Description:
        type_id에 매핑된 ChecklistItem들을 TypeItemMapping에서 조회하여
        ChecklistStatus 레코드로 복제·초기화합니다. commit은 호출부 책임입니다.
    """
    existing = await db.scalar(
        select(ChecklistStatus).where(ChecklistStatus.nest_id == nest_id).limit(1)
    )
    if existing is not None:
        raise NestChecklistAlreadyInitializedException()

    mappings = (
        await db.scalars(
            select(TypeItemMapping).where(TypeItemMapping.type_id == type_id)
        )
    ).all()
    if not mappings:
        raise NestTypeItemNotFoundException()

    statuses = [
        ChecklistStatus(nest_id=nest_id, item_id=mapping.item_id, is_checked=False)
        for mapping in mappings
    ]
    db.add_all(statuses)
    await db.flush()
    return statuses
