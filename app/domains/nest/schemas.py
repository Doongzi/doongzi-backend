from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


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
