from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.clause.schemas import ClauseAnalysisData
from app.models.enums import (
    ClauseErrorCodeEnum,
    ContractTypeEnum,
    PropertyTypeEnum,
    TaskStatusEnum,
)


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
    property_type: PropertyTypeEnum | None = Field(
        default=None,
        description="자동 판정된 주택 유형. null이면 프론트에서 수동 선택 필요",
    )
    property_type_reason: str | None = Field(
        default=None,
        description="주택 유형 판정 사유 (프론트 안내 메시지 분기용)",
    )
    property_type_candidates: list[PropertyTypeEnum] = Field(
        default_factory=list,
        description="자동 판정 과정에서 추출된 주택 유형 후보 목록",
    )
    exclusive_area: float | None = Field(
        default=None,
        description="전용면적 (㎡). 건축물대장 전유공용면적 API 조회 결과",
    )
    dong_candidates: list[str] = Field(
        default_factory=list,
        description=(
            "복수 동에 동일 호수가 존재하여 사용자 재선택이 필요한 후보 동 목록. "
            "비어있지 않으면 프론트는 이 목록을 드롭다운으로 제시하고, "
            "선택된 동을 address_detail에 포함해 재요청해야 한다. "
            "빈 리스트면 재선택 불필요."
        ),
    )
    matched_dong: str | None = Field(
        default=None,
        description=(
            "호 매칭이 단일 건이었던 경우 해당 item의 dongNm 원본값. "
            "사용자가 dong 없이 호만 입력해도 서버가 단일 동을 식별한 케이스에 "
            "값이 채워지며, 프론트는 이를 address_detail에 자동 반영해 "
            "후속 IROS 발급이 동일 동 정보를 사용하도록 한다."
        ),
    )


class NestCreateRequest(BaseModel):
    """둥지 생성 요청. property_type은 프론트에서 확정된 값을 전달한다."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    name: str = Field(..., min_length=1, max_length=100, description="둥지 이름")
    address_road: str = Field(
        ..., min_length=1, max_length=255, description="도로명 주소"
    )
    address_detail: str | None = Field(
        default=None, max_length=255, description="상세 주소"
    )
    property_type: PropertyTypeEnum = Field(
        ...,
        description="확정된 주택 유형",
    )
    contract_type: ContractTypeEnum = Field(..., description="계약 유형")
    deposit: int = Field(..., ge=0, description="보증금")
    rent: int = Field(..., ge=0, description="월세")
    exclusive_area: float | None = Field(
        default=None, gt=0, description="전용면적 (㎡)"
    )
    memo: str | None = Field(default=None, description="메모")


class NestUpdateRequest(BaseModel):
    """둥지 수정 요청. name·memo·exclusive_area·clauses를 변경할 수 있다."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    name: str | None = Field(
        default=None, min_length=1, max_length=100, description="둥지 이름"
    )
    memo: str | None = Field(default=None, description="메모")
    exclusive_area: float | None = Field(
        default=None,
        gt=0,
        description=(
            "전용면적 (㎡). 상세 페이지 수동 입력 PATCH 경로용. "
            "None 필드는 변경 없음 — model_dump(exclude_unset=True) 로 분기되므로 "
            "값을 보내지 않으면 기존 값이 유지된다."
        ),
    )
    clauses: list[str] | None = Field(
        default=None,
        description=(
            "저장할 특약 텍스트 배열. 키를 보내지 않으면 변경 없음, null이면 NULL 저장, "
            "[]이면 빈 배열 저장."
        ),
    )


class NestResolveAreaRequest(BaseModel):
    """상세 페이지에서 전용면적 재조회 요청. picker 선택 dong 을 힌트로 전달."""

    model_config = ConfigDict(
        populate_by_name=True, extra="ignore", str_strip_whitespace=True
    )

    selected_dong: str | None = Field(
        default=None,
        alias="selectedDong",
        max_length=100,
        description=(
            "사용자가 candidates 에서 선택한 ledger 동 이름 (면적 계산 힌트). "
            "최초 호출에는 None, picker 응답 후 재호출에는 dongNm 원본값. "
            "address_detail(VARCHAR(255)) 에 연결되는 경로이므로 100자 상한."
        ),
    )


class NestResolveAreaResponse(BaseModel):
    """전용면적 재조회 응답. validate-address 의 area 관련 부분집합."""

    exclusive_area: float | None = Field(
        default=None,
        description="전용면적 (㎡). None 이면 자동 확정 실패 — 프론트는 candidates 또는 수동 입력 분기.",
    )
    dong_candidates: list[str] = Field(
        default_factory=list,
        description=(
            "복수 동에 동일 호수가 존재해 사용자 재선택이 필요한 후보 동 목록. "
            "비어있지 않으면 프론트는 picker 모달을 띄우고 selected_dong 으로 재호출해야 한다."
        ),
    )
    matched_dong: str | None = Field(
        default=None,
        description=(
            "호가 단일 매칭된 경우 해당 item의 dongNm 원본값. "
            "수동 확인 버튼(예: 상세 페이지)에서 사용자가 dong 없이 호만 입력했어도 "
            "서버가 단일 동을 식별한 케이스에 값이 채워지며, "
            "프론트는 이를 address_detail에 반영해 동일 동 정보로 후속 발급을 진행한다."
        ),
    )


class ClauseLatestResultData(BaseModel):
    """Nest 상세 응답에서 저장된 특약별 최신 분석 task 상태를 표현한다."""

    input_clause: str
    task_id: uuid.UUID | None = None
    status: TaskStatusEnum | None = None
    error_code: ClauseErrorCodeEnum | None = None
    analysis: ClauseAnalysisData | None = None


class NestData(BaseModel):
    """둥지 CRUD 응답 스키마."""

    id: uuid.UUID
    user_id: uuid.UUID
    type_id: int
    property_type: PropertyTypeEnum | None = None
    contract_type: ContractTypeEnum
    address_road: str
    address_detail: str | None
    name: str
    deposit: int
    rent: int
    exclusive_area: float | None
    is_violation_building: bool | None = None
    memo: str | None
    created_at: datetime
    updated_at: datetime | None

    # 사용자에게 노출된 최신 발급 상태 (목록/상세 공통) — 숨김 자동 발급 task는 제외
    latest_registry_task_id: uuid.UUID | None = None
    latest_ledger_task_id: uuid.UUID | None = None
    latest_registry_status: TaskStatusEnum | None = None
    latest_ledger_status: TaskStatusEnum | None = None

    # 사용자에게 노출된 성공 파일 보유 여부 (목록/상세 공통).
    # 숨김 자동 발급 파일은 제외하며, 최신 task가 FAILED/PROCESSING이어도 과거 노출 성공 파일이 있으면 True.
    has_registry_file: bool = False
    has_ledger_file: bool = False

    # 파일 URL (상세 전용 — 목록에서는 None) — 사용자에게 노출된 가장 최근 SUCCESS 파일의 presigned URL.
    latest_registry_file_url: str | None = None
    latest_ledger_file_url: str | None = None

    # 특약 저장/복원 데이터. latest_clause_results는 상세/수정 응답에서만 채운다.
    clauses: list[str] | None = None
    latest_clause_results: list[ClauseLatestResultData] = Field(default_factory=list)
