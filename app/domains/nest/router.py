import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.nest.schemas import (
    NestAddressValidationData,
    NestAddressValidationRequest,
    NestCreateRequest,
    NestData,
    NestResolveAreaRequest,
    NestResolveAreaResponse,
    NestUpdateRequest,
)
from app.domains.nest.service import (
    create_nest,
    delete_nest,
    get_nest,
    get_nests,
    resolve_nest_exclusive_area,
    update_nest,
    validate_nest_address,
)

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
        BaseResponse[NestAddressValidationData]: 행정안전부 검증 완료 주소 및 property_type 판정 결과

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): access token이 유효하지 않거나 UUID 형식이 아닌 경우
        NestAddressValidationException(400): 선택한 주소가 행정안전부 검색 결과와 불일치할 경우
        NestAddressDetailValidationException(400): 상세 주소(동/층/호)가 검증 결과에 없을 경우
        InternalServerErrorException(500): 행정안전부 API 호출 실패 시

    Description:
        인증된 사용자만 주소 검증을 요청할 수 있습니다.
        다음 우편번호 팝업에서 선택한 주소를 행정안전부 도로명주소 API로 검증하고,
        상세 주소(동/층/호)를 정규화한 뒤 건축물대장 층별개요 기반 property_type 판정을 시도합니다.
    """
    validated_address = await validate_nest_address(payload)
    return BaseResponse(data=validated_address)


@router.get(
    "",
    response_model=BaseResponse[list[NestData]],
    status_code=status.HTTP_200_OK,
)
async def list_nests(
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[list[NestData]]:
    """
    Input:
        - user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        - db (AsyncSession): 데이터베이스 세션

    Output:
        BaseResponse[list[NestData]]: 사용자의 둥지 목록 (생성일 오름차순)

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우

    Description:
        인증된 사용자가 소유한 둥지 목록을 조회합니다.
    """
    data = await get_nests(db, user_id)
    return BaseResponse(data=data)


@router.get(
    "/{nest_id}",
    response_model=BaseResponse[NestData],
    status_code=status.HTTP_200_OK,
)
async def get_nest_detail(
    nest_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[NestData]:
    """
    Input:
        - nest_id (uuid.UUID): 조회할 둥지 ID (경로 파라미터)
        - user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        - db (AsyncSession): 데이터베이스 세션

    Output:
        BaseResponse[NestData]: 둥지 상세 정보

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        인증된 사용자가 소유한 특정 둥지의 상세 정보를 조회합니다.
    """
    data = await get_nest(db, nest_id, user_id)
    return BaseResponse(data=data)


@router.post(
    "",
    response_model=BaseResponse[NestData],
    status_code=status.HTTP_201_CREATED,
)
async def create_nest_endpoint(
    payload: NestCreateRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[NestData]:
    """
    Input:
        - payload (NestCreateRequest): 둥지 생성 요청 데이터 (이름, 주소, 보증금, 월세 등)
        - user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        - db (AsyncSession): 데이터베이스 세션

    Output:
        BaseResponse[NestData]: 생성된 둥지 정보

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        PropertyTypeNotFoundException(404): 주택유형 시드 데이터 없음

    Description:
        validate-address 단계에서 확정된 property_type으로 둥지를 생성합니다.
    """
    data = await create_nest(db, user_id, payload)
    return BaseResponse(data=data)


@router.patch(
    "/{nest_id}",
    response_model=BaseResponse[NestData],
    status_code=status.HTTP_200_OK,
)
async def update_nest_endpoint(
    nest_id: uuid.UUID,
    payload: NestUpdateRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[NestData]:
    """
    Input:
        - nest_id (uuid.UUID): 수정할 둥지 ID (경로 파라미터)
        - payload (NestUpdateRequest): 수정 요청 데이터 (None 필드는 변경 없음)
        - user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        - db (AsyncSession): 데이터베이스 세션

    Output:
        BaseResponse[NestData]: 수정된 둥지 정보

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우
        PropertyTypeNotFoundException(404): 유효하지 않은 주택유형 코드

    Description:
        인증된 사용자가 소유한 둥지의 정보를 수정합니다.
    """
    data = await update_nest(db, nest_id, user_id, payload)
    return BaseResponse(data=data)


@router.post(
    "/{nest_id}/resolve-area",
    response_model=BaseResponse[NestResolveAreaResponse],
    status_code=status.HTTP_200_OK,
)
async def resolve_nest_area_endpoint(
    nest_id: uuid.UUID,
    payload: NestResolveAreaRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[NestResolveAreaResponse]:
    """
    Input:
        - nest_id (uuid.UUID): 대상 둥지 ID (경로 파라미터)
        - payload (NestResolveAreaRequest): picker 선택 dongNm (최초 호출은 selectedDong=null)
        - user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        - db (AsyncSession): 데이터베이스 세션

    Output:
        BaseResponse[NestResolveAreaResponse]: 확정 면적 또는 재선택 후보

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        상세 페이지에서 "전용면적 확인하기" 버튼으로 호출. JUSO 재조회 후
        건축물대장 전유공용면적 API 로 면적을 시도하고, 복수 동 ambiguity 가 있으면
        dong_candidates 를 돌려준다. 확정 시 nest.exclusive_area 가 갱신되며,
        selected_dong 이 주어진 확정 케이스는 nest.address_detail 도 함께 갱신된다.
    """
    data = await resolve_nest_exclusive_area(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        selected_dong=payload.selected_dong,
    )
    return BaseResponse(data=data)


@router.delete(
    "/{nest_id}",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def delete_nest_endpoint(
    nest_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[None]:
    """
    Input:
        - nest_id (uuid.UUID): 삭제할 둥지 ID (경로 파라미터)
        - user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        - db (AsyncSession): 데이터베이스 세션

    Output:
        BaseResponse[None]: 삭제 성공 응답 (data 없음)

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        인증된 사용자가 소유한 둥지를 삭제합니다.
        Hard delete로 ChecklistStatus, IssuanceTask는 CASCADE 삭제됩니다.
    """
    await delete_nest(db, nest_id, user_id)
    return BaseResponse(data=None)
