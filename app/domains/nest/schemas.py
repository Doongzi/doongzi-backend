import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import PropertyTypeEnum


class DaumPostcodeAddressPayload(BaseModel):
    """다음 우편번호 팝업에서 선택된 주소 데이터."""

    model_config = ConfigDict(
        populate_by_name=True,
        extra="ignore",
        str_strip_whitespace=True,
    )

    address: str | None = Field(
        default=None, description="기본 주소 (도로명 또는 지번)"
    )
    address_type: Literal["R", "J"] | None = Field(
        default=None, alias="addressType", description="주소 유형 (R: 도로명, J: 지번)"
    )
    bname: str | None = Field(default=None, description="법정동/법정리 이름")
    building_name: str | None = Field(
        default=None, alias="buildingName", description="건물명"
    )
    apartment: Literal["Y", "N"] | None = Field(
        default=None, description="공동주택 여부 (Y/N)"
    )
    zonecode: str | None = Field(default=None, description="우편번호")
    jibun_address: str | None = Field(
        default=None, alias="jibunAddress", description="지번 주소"
    )
    road_address: str | None = Field(
        default=None, alias="roadAddress", description="도로명 주소"
    )


class NestAddressValidationRequest(BaseModel):
    """둥지 주소 검증 요청 스키마."""

    model_config = ConfigDict(
        populate_by_name=True,
        extra="ignore",
        str_strip_whitespace=True,
    )

    selected_address: DaumPostcodeAddressPayload = Field(
        alias="selectedAddress", description="다음 우편번호 팝업에서 선택한 주소"
    )
    address_detail: str | None = Field(
        default=None, alias="addressDetail", description="상세 주소 (동/층/호 등)"
    )


class NestAddressValidationData(BaseModel):
    """둥지 주소 검증 응답 데이터."""

    road_address: str = Field(..., description="검증된 도로명 주소")
    jibun_address: str | None = Field(default=None, description="지번 주소")
    zonecode: str | None = Field(default=None, description="우편번호")
    building_name: str | None = Field(default=None, description="건물명")
    address_detail: str | None = Field(default=None, description="정규화된 상세 주소")
    full_address: str = Field(..., description="도로명 주소 + 상세 주소 결합 전체 주소")
    detail_validated: bool = Field(
        ..., description="상세 주소 행정안전부 검증 성공 여부"
    )
    dong: str | None = Field(default=None, description="동 (예: A동)")
    floor: str | None = Field(default=None, description="층 (예: 2층)")
    ho: str | None = Field(default=None, description="호 (예: 201호)")
    adm_cd: str = Field(..., description="행정구역코드")
    rn_mgt_sn: str = Field(..., description="도로명코드")
    udrt_yn: str = Field(..., description="지하 여부 (0: 지상, 1: 지하)")
    buld_mnnm: str = Field(..., description="건물 본번")
    buld_slno: str = Field(..., description="건물 부번")
    bd_mgt_sn: str | None = Field(default=None, description="건물관리번호")


class NestCreateRequest(BaseModel):
    """둥지 생성 요청. property_type은 백엔드가 건축물대장 API로 자동 결정."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    name: str = Field(..., min_length=1, max_length=100, description="둥지 이름")
    address_road: str = Field(
        ..., min_length=1, max_length=255, description="도로명 주소"
    )
    address_detail: str | None = Field(
        default=None, max_length=255, description="상세 주소"
    )
    floor_no: int | None = Field(
        default=None, description="층 번호 (양수=지상, 음수=지하). 주소 검증에서 추출."
    )
    deposit: int | None = Field(default=None, ge=0, description="보증금")
    rent: int | None = Field(default=None, ge=0, description="월세")
    memo: str | None = Field(default=None, description="메모")
    image_url: str | None = Field(
        default=None, max_length=100, description="이미지 URL"
    )


class NestUpdateRequest(BaseModel):
    """둥지 수정 요청. None 필드는 변경 없음."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(
        default=None, min_length=1, max_length=100, description="둥지 이름"
    )
    property_type: PropertyTypeEnum | None = Field(
        default=None, description="주택 유형 (수동 교정용)"
    )
    address_road: str | None = Field(
        default=None, min_length=1, max_length=255, description="도로명 주소"
    )
    address_detail: str | None = Field(
        default=None, max_length=255, description="상세 주소"
    )
    deposit: int | None = Field(default=None, ge=0, description="보증금")
    rent: int | None = Field(default=None, ge=0, description="월세")
    memo: str | None = Field(default=None, description="메모")
    image_url: str | None = Field(
        default=None, max_length=100, description="이미지 URL"
    )


class NestData(BaseModel):
    """둥지 CRUD 응답 스키마."""

    id: uuid.UUID
    user_id: uuid.UUID
    type_id: int
    property_type: PropertyTypeEnum | None = None
    address_road: str
    address_detail: str | None
    name: str
    deposit: int | None
    rent: int | None
    memo: str | None
    image_url: str | None
    created_at: datetime
    updated_at: datetime | None
