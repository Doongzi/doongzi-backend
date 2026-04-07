import logging
import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.domains.nest.exceptions import (
    NestChecklistAlreadyInitializedException,
    NestInvalidStateException,
    NestNotFoundException,
    NestPermissionException,
    NestTypeItemNotFoundException,
    PropertyTypeNotFoundException,
)
from app.domains.nest.schemas import (
    NestAddressValidationData,
    NestAddressValidationRequest,
    NestCreateRequest,
    NestData,
    NestUpdateRequest,
)
from app.domains.nest.utils import NestJusoAddressValidator, ValidatedNestAddress
from app.domains.nest.utils.building_ledger import (
    PropertyTypeResolutionResult,
    build_ledger_address_params,
    fetch_exclusive_area,
    resolve_property_type_from_validated_address,
)
from app.models.checklist import ChecklistStatus
from app.models.enums import DocumentTypeEnum, PropertyTypeEnum
from app.models.nest import Nest, PropertyType, TypeItemMapping

logger = logging.getLogger("nest.service")


def _to_nest_address_validation_data(
    *,
    validated_address: ValidatedNestAddress,
    resolution_result: PropertyTypeResolutionResult,
    exclusive_area: float | None = None,
) -> NestAddressValidationData:
    return NestAddressValidationData(
        road_address=validated_address.road_address,
        jibun_address=validated_address.jibun_address,
        zonecode=validated_address.zonecode,
        building_name=validated_address.building_name,
        address_detail=validated_address.address_detail,
        full_address=validated_address.full_address,
        detail_validated=validated_address.detail_validated,
        dong=validated_address.dong,
        floor=validated_address.floor,
        ho=validated_address.ho,
        adm_cd=validated_address.adm_cd,
        rn_mgt_sn=validated_address.rn_mgt_sn,
        udrt_yn=validated_address.udrt_yn,
        buld_mnnm=validated_address.buld_mnnm,
        buld_slno=validated_address.buld_slno,
        bd_mgt_sn=validated_address.bd_mgt_sn,
        property_type=resolution_result.property_type,
        property_type_reason=resolution_result.reason,
        property_type_candidates=resolution_result.candidates,
        exclusive_area=exclusive_area,
    )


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
        InternalServerErrorException(500): 행정안전부 API 호출 실패 시

    Description:
        행정안전부 도로명주소 API를 통해 선택된 주소를 검증하고,
        상세 주소(동/층/호)를 정규화한 뒤 건축물대장 층별개요 기반으로
        property_type 자동 판정을 시도하여 반환합니다.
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
        resolution_result = await resolve_property_type_from_validated_address(
            validated_address=validated_address,
            http_client=http_client,
            service_key=settings.BUILDING_REGISTER_SERVICE_KEY,
        )

        # 전유공용면적 API로 전용면적 조회 (실패해도 주소 검증 자체는 성공)
        exclusive_area: float | None = None
        try:
            address_params = build_ledger_address_params(validated_address)
            exclusive_area = await fetch_exclusive_area(
                address_params=address_params,
                http_client=http_client,
                service_key=settings.BUILDING_REGISTER_SERVICE_KEY,
                dong_nm=validated_address.dong,
                ho_nm=validated_address.ho,
            )
        except Exception:
            logger.warning("전용면적 조회 실패, None으로 진행")

        return _to_nest_address_validation_data(
            validated_address=validated_address,
            resolution_result=resolution_result,
            exclusive_area=exclusive_area,
        )
    finally:
        if owns_client:
            await http_client.aclose()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_property_type_id(
    db: AsyncSession, property_type_enum: PropertyTypeEnum
) -> int:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        property_type_enum (PropertyTypeEnum): 조회할 주택유형 enum

    Output:
        int: property_type 테이블의 PK (type_id)

    Exception:
        PropertyTypeNotFoundException(404): 해당 enum에 매핑된 레코드가 없는 경우

    Description:
        PropertyTypeEnum 값으로 property_type 테이블을 조회하여 PK를 반환합니다.
    """
    result = await db.execute(
        select(PropertyType.id).where(PropertyType.code == property_type_enum)
    )
    type_id = result.scalar_one_or_none()
    if not type_id:
        raise PropertyTypeNotFoundException()
    return type_id


def _to_nest_data(nest: Nest) -> NestData:
    """
    Input:
        nest (Nest): 둥지 ORM 객체

    Output:
        NestData: API 응답용 Pydantic 스키마

    Exception:
        없음

    Description:
        Nest ORM 객체를 NestData Pydantic 스키마로 변환합니다.
    """
    return NestData(
        id=nest.id,
        user_id=nest.user_id,
        type_id=nest.type_id,
        property_type=nest.property_type.code if nest.property_type else None,
        contract_type=nest.contract_type,
        address_road=nest.address_road,
        address_detail=nest.address_detail,
        name=nest.name,
        deposit=nest.deposit,
        rent=nest.rent,
        exclusive_area=nest.exclusive_area,
        memo=nest.memo,
        created_at=nest.created_at,
        updated_at=nest.updated_at,
    )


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


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


async def get_nests(db: AsyncSession, user_id: uuid.UUID) -> list[NestData]:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 조회 사용자 ID

    Output:
        list[NestData]: 사용자의 둥지 목록 (생성일 오름차순)

    Exception:
        없음

    Description:
        인증된 사용자가 소유한 둥지 전체를 생성일 오름차순으로 조회합니다.
    """
    result = await db.execute(
        select(Nest)
        .options(selectinload(Nest.property_type))
        .where(Nest.user_id == user_id)
        .order_by(Nest.created_at.asc())
    )
    nests = result.scalars().all()
    return [_to_nest_data(n) for n in nests]


async def get_nest(
    db: AsyncSession, nest_id: uuid.UUID, user_id: uuid.UUID
) -> NestData:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        nest_id (uuid.UUID): 조회할 둥지 ID
        user_id (uuid.UUID): 조회 사용자 ID

    Output:
        NestData: 둥지 상세 정보

    Exception:
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        둥지 ID로 단건 조회 후 소유권을 검증하여 상세 정보를 반환합니다.
    """
    result = await db.execute(
        select(Nest).options(selectinload(Nest.property_type)).where(Nest.id == nest_id)
    )
    nest = result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()
    return _to_nest_data(nest)


async def create_nest(
    db: AsyncSession, user_id: uuid.UUID, payload: NestCreateRequest
) -> NestData:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 생성 사용자 ID
        payload (NestCreateRequest): 둥지 생성 요청 데이터

    Output:
        NestData: 생성된 둥지 정보

    Exception:
        PropertyTypeNotFoundException(404): 주택유형 시드 데이터 없음
        NestTypeItemNotFoundException(404): 주택유형에 매핑된 체크리스트 항목 없음

    Description:
        1. 프론트에서 확정된 property_type으로 PropertyType 테이블의 type_id 조회
        2. Nest INSERT
        3. 체크리스트 초기화 (주택유형에 매핑된 ChecklistStatus 생성)
        4. commit (한 트랜잭션)
        5. Celery 건축물대장 PDF 발급 dispatch (fire-and-forget)
    """
    type_id = await _get_property_type_id(db, payload.property_type)

    nest = Nest(
        user_id=user_id,
        type_id=type_id,
        name=payload.name,
        address_road=payload.address_road,
        address_detail=payload.address_detail,
        contract_type=payload.contract_type,
        deposit=payload.deposit,
        rent=payload.rent,
        exclusive_area=payload.exclusive_area,
        memo=payload.memo,
    )
    db.add(nest)
    await db.flush()

    await initialize_checklist_for_nest(db, nest.id, type_id)

    await db.commit()
    await db.refresh(nest, attribute_names=["property_type"])

    try:
        from app.domains.checklist.services.issuance_service import request_issuance

        await request_issuance(db, nest.id, user_id, DocumentTypeEnum.LEDGER)
    except Exception:
        logger.exception("건축물대장 발급 dispatch 실패: nest_id=%s", nest.id)

    return _to_nest_data(nest)


async def update_nest(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: NestUpdateRequest,
) -> NestData:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        nest_id (uuid.UUID): 수정할 둥지 ID
        user_id (uuid.UUID): 수정 사용자 ID
        payload (NestUpdateRequest): 수정 요청 데이터 (None 필드는 변경 없음)

    Output:
        NestData: 수정된 둥지 정보

    Exception:
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우
        PropertyTypeNotFoundException(404): 유효하지 않은 주택유형 코드
        NestInvalidStateException(400): 수정 후 필수 필드(contract_type/deposit/rent)가 유효하지 않은 경우

    Description:
        인증된 사용자가 소유한 둥지의 정보를 수정합니다.
        property_type 변경 시 PropertyType 테이블에서 type_id를 재조회합니다.
        수정 후 최종 상태가 contract_type 존재, deposit >= 0, rent >= 0을 만족하는지 검증합니다.
    """
    result = await db.execute(
        select(Nest).options(selectinload(Nest.property_type)).where(Nest.id == nest_id)
    )
    nest = result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    update_data = payload.model_dump(exclude_unset=True)

    # property_type 변경 시 type_id 갱신
    if "property_type" in update_data:
        new_type_enum = update_data.pop("property_type")
        if new_type_enum is not None:
            nest.type_id = await _get_property_type_id(db, new_type_enum)

    for field, value in update_data.items():
        setattr(nest, field, value)

    # 최종 상태 검증: contract_type/deposit/rent 필수 + 음수 불가
    errors: list[str] = []
    if nest.contract_type is None:
        errors.append("contract_type은 필수입니다.")
    if nest.deposit is None or nest.deposit < 0:
        errors.append("deposit은 0 이상이어야 합니다.")
    if nest.rent is None or nest.rent < 0:
        errors.append("rent는 0 이상이어야 합니다.")
    if errors:
        raise NestInvalidStateException(detail=" ".join(errors))

    await db.commit()
    await db.refresh(nest, attribute_names=["property_type"])
    return _to_nest_data(nest)


async def delete_nest(db: AsyncSession, nest_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        nest_id (uuid.UUID): 삭제할 둥지 ID
        user_id (uuid.UUID): 삭제 사용자 ID

    Exception:
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        Hard delete. CASCADE로 ChecklistStatus, IssuanceTask 삭제.
        File, LLMReport는 SET_NULL로 nest_id만 해제.
    """
    result = await db.execute(select(Nest).where(Nest.id == nest_id))
    nest = result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    await db.delete(nest)
    await db.commit()
