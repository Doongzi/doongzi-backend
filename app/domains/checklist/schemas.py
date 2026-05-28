import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    ChecklistStatusEnum,
    RegistryChangeStatusEnum,
    StageEnum,
    TaskStatusEnum,
    InsuranceStatusEnum,
    RiskLevelEnum,
)


class ManualUploadPresignData(BaseModel):
    """
    수동 업로드용 presigned PUT URL 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/manual-upload-url 응답에 사용합니다.
        - 클라이언트는 upload_url로 PDF를 PUT한 뒤 s3_key를 complete 호출에 전달합니다.
    """

    upload_url: str = Field(..., description="S3 presigned PUT URL (10분 유효)")
    s3_key: str = Field(..., description="업로드 대상 S3 오브젝트 키")


class ManualUploadCompleteRequest(BaseModel):
    """
    수동 업로드 완료 요청 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/manual-upload-complete 요청에 사용합니다.
    """

    s3_key: str = Field(
        ..., max_length=500, description="presign 단계에서 발급받은 S3 오브젝트 키"
    )


class ManualUploadCompleteData(BaseModel):
    """
    수동 업로드 완료 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/manual-upload-complete 응답에 사용합니다.
        - 최신 파일 URL 등은 포함하지 않으며, 클라이언트는 이후 nest 재조회로 최신 상태를 얻습니다.
    """

    issuance_task_id: uuid.UUID
    status: TaskStatusEnum


class IssuanceData(BaseModel):
    """
    발급 요청 생성 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/{docType}/issue 응답에 사용합니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum


class IssuanceStatusData(BaseModel):
    """
    발급 상태 조회 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/analysis/{docType}/issue/{taskId} 응답에 사용합니다.
        - SUCCESS 시 file_url, ocr_task_id가 채워집니다.
        - FAILED 시 error_code가 채워집니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum
    file_url: str | None = None
    error_code: str | None = None
    ocr_task_id: uuid.UUID | None = None


class RegistryReissueReadinessData(BaseModel):
    """
    등기부등본 재발급 진입 가능 여부 응답 스키마입니다.
    """

    can_reissue: bool
    reason: Literal[
        "READY",
        "NO_REGISTRY_FILE",
        "NO_PREVIOUS_REPORT",
        "OCR_NOT_READY",
        "SOURCE_STATUS_NOT_FOUND",
        "SOURCE_STATUS_NOT_ALLOWED",
        "ACTIVE_REGISTRY_ISSUANCE_EXISTS",
    ]
    previous_file_id: uuid.UUID | None = None
    previous_report_id: uuid.UUID | None = None
    source_status_id: uuid.UUID | None = None
    source_item_key: str | None = None
    target_item_key: str | None = None
    active_task_id: uuid.UUID | None = None


class RegistryReissueRequest(BaseModel):
    """
    등기부등본 재발급 요청 스키마입니다.
    """

    source_status_id: uuid.UUID


class RegistryReissueData(BaseModel):
    """
    등기부등본 재발급 요청 생성 응답 스키마입니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum
    change_status: RegistryChangeStatusEnum | None = None
    source_status_id: uuid.UUID
    source_item_key: str
    target_item_key: str


class RegistryReissueManualUploadUrlRequest(BaseModel):
    """Registry reissue manual upload URL request schema."""

    source_status_id: uuid.UUID


class RegistryReissueManualUploadCompleteRequest(BaseModel):
    """Registry reissue manual upload completion request schema."""

    source_status_id: uuid.UUID
    s3_key: str = Field(..., max_length=500)


class RegistryReissueStatusData(BaseModel):
    """Registry reissue status response schema."""

    task_id: uuid.UUID
    issuance_status: TaskStatusEnum
    file_url: str | None = None
    error_code: str | None = None
    ocr_task_id: uuid.UUID | None = None
    ocr_status: TaskStatusEnum | None = None
    ocr_error_code: str | None = None
    change_status: RegistryChangeStatusEnum | None = None
    previous_report_id: uuid.UUID | None = None
    source_status_id: uuid.UUID | None = None
    source_item_key: str | None = None
    target_item_key: str | None = None
    issued_at: datetime | None = None


class OcrStatusData(BaseModel):
    """
    OCR 상태 조회 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/analysis/registry/ocr/{taskId} 응답에 사용합니다.
        - FAILED 시 error_code가 채워집니다.
    """

    task_id: uuid.UUID
    status: TaskStatusEnum
    error_code: str | None = None


class LLMReportData(BaseModel):
    """
    LLM 분석 보고서 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/registry/llm 응답에 사용합니다.
    """

    id: uuid.UUID
    nest_id: uuid.UUID | None
    file_id: uuid.UUID | None
    output_report: dict[str, Any]
    summary: dict[str, Any] | None
    ai_model: str
    created_at: datetime


class RegistryLlmAnalyzeRequest(BaseModel):
    """
    REGISTRY LLM 분석 요청 스키마입니다.

    Description:
        - reissue_task_id가 없으면 기존 최초 분석 흐름을 유지합니다.
        - reissue_task_id가 있으면 재발급 후 재분석 완료 처리를 백엔드에서 수행합니다.
    """

    reissue_task_id: uuid.UUID | None = None
    source_status_id: uuid.UUID | None = None


class LedgerAnalysisRequest(BaseModel):
    """
    건축물대장 분석 요청 스키마입니다.

    Description:
        - source_status_id가 있으면 분석 완료 후 BUILDING_ANALYZE 체크리스트 항목을 완료 처리합니다.
        - 분석은 rule 기반 판정 위에 LLM 보조 설명을 추가해 리포트를 생성합니다.
    """

    source_status_id: uuid.UUID | None = None


class RegistryLlmReadinessData(BaseModel):
    """
    등기부등본 LLM 분석 가능 상태 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/analysis/registry/llm/readiness 응답에 사용합니다.
        - 최신 REGISTRY 파일, OCR 상태, 최신 LLM 리포트 존재 여부를 함께 제공합니다.
    """

    has_file: bool = Field(
        ..., description="해당 둥지에 REGISTRY 파일이 존재하는지 여부"
    )
    file_id: uuid.UUID | None = Field(
        default=None, description="최신 REGISTRY 파일 ID (없으면 null)"
    )
    ocr_task_id: uuid.UUID | None = Field(
        default=None,
        description="최신 REGISTRY 파일에 연결된 OCR 태스크 ID (없으면 null)",
    )
    ocr_status: TaskStatusEnum | None = Field(
        default=None,
        description="OCR 태스크 상태 (PENDING/PROCESSING/SUCCESS/FAILED, 없으면 null)",
    )
    ocr_error_code: str | None = Field(
        default=None, description="OCR 실패 시 에러 코드 (FAILED 상태일 때만 채워짐)"
    )
    can_analyze: bool = Field(
        ...,
        description="LLM 분석을 새로 트리거할 수 있는지 여부 (ocr_text가 준비된 경우 true)",
    )
    reason: Literal[
        "READY",
        "NO_FILE",
        "OCR_PENDING",
        "OCR_FAILED",
        "NO_OCR_TEXT",
        "NO_OCR_TASK",
    ] = Field(
        ...,
        description=(
            "현재 분석 가능 상태의 사유 코드. "
            "READY=분석 가능, NO_FILE=파일 없음, OCR_PENDING=OCR 진행 중, "
            "OCR_FAILED=OCR 실패, NO_OCR_TEXT=OCR 완료지만 텍스트 없음, "
            "NO_OCR_TASK=파일은 있는데 OCR 태스크 미생성"
        ),
    )
    latest_report_id: uuid.UUID | None = Field(
        default=None, description="최신 LLM 리포트 ID (없으면 null)"
    )
    latest_report_created_at: datetime | None = Field(
        default=None, description="최신 LLM 리포트 생성 시각 (없으면 null)"
    )


class LedgerAnalysisReadinessData(BaseModel):
    """
    건축물대장 분석 가능 상태 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/analysis/ledger/readiness 응답에 사용합니다.
        - 최신 PRIMARY LEDGER 파일과 pdfplumber 파싱 상태, 최신 리포트 존재 여부를 함께 제공합니다.
    """

    has_file: bool = Field(
        ..., description="해당 둥지에 분석 가능한 PRIMARY LEDGER 파일이 존재하는지 여부"
    )
    file_id: uuid.UUID | None = Field(
        default=None, description="최신 PRIMARY LEDGER 파일 ID (없으면 null)"
    )
    parse_status: Literal["PENDING", "PROCESSING", "READY", "FAILED"] | None = Field(
        default=None, description="건축물대장 파싱 상태"
    )
    parse_error_code: str | None = Field(
        default=None, description="파싱 실패 시 에러 코드"
    )
    parse_warnings: list[str] = Field(
        default_factory=list, description="파싱 경고 코드 목록"
    )
    can_analyze: bool = Field(
        ..., description="건축물대장 분석을 새로 트리거할 수 있는지 여부"
    )
    reason: Literal[
        "READY",
        "NO_FILE",
        "NO_PARSED_TEXT",
        "PARSE_PENDING",
        "PARSE_FAILED",
    ] = Field(
        ...,
        description=(
            "현재 분석 가능 상태의 사유 코드. "
            "READY=분석 가능, NO_FILE=파일 없음, NO_PARSED_TEXT=파싱 결과 없음, "
            "PARSE_PENDING=파싱 진행 중, PARSE_FAILED=파싱 실패"
        ),
    )
    latest_report_id: uuid.UUID | None = Field(
        default=None, description="최신 건축물대장 분석 리포트 ID (없으면 null)"
    )
    latest_report_created_at: datetime | None = Field(
        default=None, description="최신 건축물대장 분석 리포트 생성 시각 (없으면 null)"
    )


class ChecklistStatusData(BaseModel):
    """
    체크리스트 진행 상황 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/checklist 응답에 사용합니다.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(..., description="체크리스트 상태 ID")
    item_key: str = Field(..., description="팩토리 파이프라인 기반 항목 키")
    status: ChecklistStatusEnum = Field(
        ..., description="진행 상태 (LOCKED/TODO/SUCCESS)"
    )


class ChecklistToggleRequest(BaseModel):
    """
    체크리스트 항목 토글 요청 스키마입니다.

    Description:
        - PATCH /nests/{nestId}/checklist/{statusId} 요청에 사용합니다.
        - TODO ↔ SUCCESS 전환만 허용합니다. LOCKED 상태는 직접 지정할 수 없습니다.
    """

    status: Literal[ChecklistStatusEnum.TODO, ChecklistStatusEnum.SUCCESS] = Field(
        ...,
        description="변경할 진행 상태 (TODO 또는 SUCCESS만 허용, LOCKED 직접 지정 불가)",
    )


class ChecklistToggleItem(BaseModel):
    """
    토글로 인해 변경된 단일 항목 스키마입니다.
    """

    status_id: uuid.UUID = Field(..., description="ChecklistStatus ID")
    status: ChecklistStatusEnum = Field(..., description="변경된 진행 상태")


class ChecklistToggleData(BaseModel):
    """
    체크리스트 항목 토글 응답 스키마입니다.

    Description:
        - PATCH /nests/{nestId}/checklist/{statusId} 응답에 사용합니다.
    """

    updated: list[ChecklistToggleItem] = Field(..., description="변경된 항목 목록")


class StageProgressData(BaseModel):
    """
    단계별 진행률 스키마입니다.

    Description:
        - GET /nests/{nestId}/checklist/progress 응답의 by_stage 배열 요소에 사용합니다.
    """

    stage: StageEnum = Field(..., description="단계 (PRE/CONTRACT/POST)")
    total: int = Field(..., description="해당 단계 전체 항목 수")
    checked: int = Field(..., description="해당 단계 완료 항목 수")
    progress_percent: int = Field(..., description="해당 단계 진행률 (0~100)")


class ChecklistProgressData(BaseModel):
    """
    진행률 대시보드 응답 스키마입니다.

    Description:
        - GET /nests/{nestId}/checklist/progress 응답에 사용합니다.
        - stage 쿼리 파라미터가 없으면 전체 단계 집계, 있으면 해당 단계만 집계합니다.
    """

    total: int = Field(..., description="전체 항목 수")
    checked: int = Field(..., description="완료 항목 수")
    progress_percent: int = Field(..., description="전체 진행률 (0~100)")
    by_stage: list[StageProgressData] = Field(..., description="단계별 진행률")


# ────────────────────────────────────────────────────────────────
# 깡통전세 위험도 분석
# ────────────────────────────────────────────────────────────────


class RiskAnalysisRequest(BaseModel):
    """
    깡통전세 위험도 분석 요청 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/risk 요청에 사용합니다.
        - senior_claim_amount는 다가구 주택일 때만 선택적으로 입력합니다.
        - 미입력 시 역산하여 "ㅇㅇ원 이상이면 위험" 형태로 안내합니다.
    """

    senior_claim_amount: int | None = Field(
        default=None,
        ge=0,
        description="선순위채권 총액 (원). 다가구 주택일 때만 입력. 미입력 시 역산 안내.",
    )


class RiskInputsData(BaseModel):
    """위험도 분석에 사용된 입력값 스냅샷."""

    deposit: int = Field(..., description="보증금 (원)")
    exclusive_area: float | None = Field(None, description="전용면적 (㎡)")
    estimated_price: int = Field(..., description="산출 시세 (원)")
    price_source: str = Field(..., description="시세 출처 (rtech, realtyprice 등)")
    price_rank: int = Field(..., description="사용된 Waterfall Rank (1~6)")
    senior_claim_amount: int | None = Field(
        None, description="선순위채권 (원). 다가구만 해당."
    )


class RiskThresholdData(BaseModel):
    """선순위채권 미입력 시 역산 결과."""

    safe_threshold: int = Field(
        ..., description="이 금액 이하면 SAFE (선순위+보증금 <= 시세×70%)"
    )
    caution_threshold: int = Field(
        ..., description="이 금액 이하면 CAUTION (선순위+보증금 <= 시세×80%)"
    )
    danger_threshold: int = Field(
        ..., description="이 금액 이하면 DANGER (선순위+보증금 <= 시세×90%)"
    )
    message: str = Field(
        ..., description="사용자 안내 메시지 (예: '선순위채권 X원 이상이면 위험')"
    )


class RiskAnalysisData(BaseModel):
    """
    깡통전세 위험도 분석 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/risk 응답에 사용합니다.
    """

    # 입력값 스냅샷
    inputs: RiskInputsData

    # 핵심 지표
    risk_ratio: float = Field(
        ..., description="위험도: (선순위채권+보증금)/시세. 0~1+ (1 초과 시 깡통)"
    )
    gap_ratio: float = Field(..., description="안전마진: (시세-보증금)/시세×100 (%)")

    # 판정 결과
    risk_level: RiskLevelEnum = Field(
        ..., description="위험 등급: SAFE, CAUTION, DANGER, CRITICAL"
    )
    risk_description: str = Field(..., description="판정 근거 설명")

    # 보증보험 (미확인 시 NULL)
    insurance_eligible: bool | None = Field(
        None, description="보증보험 가입 요건 충족 여부 (NULL=미확인 또는 7일 경과)"
    )
    insurance_ineligible_reasons: list[str] | None = Field(
        None, description="보증보험 미충족 사유"
    )

    # 경고 / 주의사항 (보증보험 stale 안내 등)
    warnings: list[str] = Field(
        default_factory=list,
        description="주의사항 (예: '보증보험 판정 결과가 7일 경과. 재확인 필요')",
    )

    # 선순위채권 미입력 시 역산 결과 (다가구만)
    threshold: RiskThresholdData | None = Field(
        None, description="선순위채권 미입력 시 역산 결과. 다가구만 해당."
    )

    # 공식 설명
    formula: str = Field(
        default="(선순위채권 + 보증금) / 시세",
        description="위험도 계산 공식",
    )


# ────────────────────────────────────────────────────────────────
# 보증보험 가입 가능 여부 판정
# ────────────────────────────────────────────────────────────────


class InsuranceAnalysisRequest(BaseModel):
    """
    보증보험 가입 가능 여부 판정 요청 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/insurance 요청에 사용합니다.
        - senior_claim_amount는 다가구 주택의 선순위 임차인 보증금 합계입니다.
    """

    senior_claim_amount: int | None = Field(
        default=None,
        ge=0,
        description="선순위 임차인 보증금 합계 (원). 다가구 주택일 때만 입력.",
    )


class IneligibleReasonData(BaseModel):
    """보증보험 미가입 사유."""

    code: str = Field(..., description="미충족 사유 코드")
    message: str = Field(..., description="미충족 사유 메시지")


class InsuranceAnalysisDetail(BaseModel):
    """보증보험 판정에 사용된 상세 분석 데이터."""

    deposit: int = Field(..., description="전세보증금 (원)")
    estimated_price: int | None = Field(None, description="산출 시세 (원)")
    region: str = Field(..., description="지역 구분 (수도권/기타)")
    deposit_limit: int = Field(..., description="전세보증금 한도 (원)")
    prior_lien_total: int = Field(..., description="선순위채권 합계 (원)")
    prior_lien_ratio: float | None = Field(None, description="선순위채권비율 (%)")
    collateral_ratio: float | None = Field(None, description="담보인정비율 (%)")
    is_violation_building: bool | None = Field(None, description="위반건축물 여부")
    has_ocr_data: bool = Field(..., description="등기부등본 OCR 데이터 존재 여부")
    has_rights_infringement: bool = Field(..., description="권리침해 존재 여부")
    rights_infringement_details: list[str] = Field(
        default_factory=list, description="권리침해 상세 (경매, 압류 등)"
    )


class InsuranceAnalysisData(BaseModel):
    """
    보증보험 가입 가능 여부 판정 응답 스키마입니다.

    Description:
        - POST /nests/{nestId}/analysis/insurance 응답에 사용합니다.
        - status가 PENDING이면 시세 또는 OCR 데이터 부재로 완전한 판정 불가.
        - warnings에 판정 보류 사유가 포함됩니다.
    """

    status: InsuranceStatusEnum = Field(
        ...,
        description="판정 상태: ELIGIBLE(가입가능), INELIGIBLE(불가), PENDING(보류)",
    )
    eligible: bool | None = Field(
        None, description="보증보험 가입 가능 여부 (PENDING 시 None)"
    )
    ineligible_reasons: list[IneligibleReasonData] = Field(
        default_factory=list, description="미충족 사유 목록"
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="판정 시 주의사항 (시세 미조회, OCR 부재 등)",
    )
    analysis: InsuranceAnalysisDetail = Field(..., description="상세 분석 데이터")


# ────────────────────────────────────────────────────────────────
# 저장된 분석 결과 조회 (GET /analysis/risk, /analysis/insurance)
# ────────────────────────────────────────────────────────────────


class RiskReportData(BaseModel):
    """저장된 깡통전세 분석 결과(GET 응답).

    UnderwaterRiskReport row를 그대로 매핑한 DTO. POST 응답과 달리 inputs 스냅샷,
    risk_ratio, threshold 등 분석 시점에만 의미있는 필드는 제외한다.
    """

    deposit: int = Field(..., description="전세보증금 (원)")
    estimated_price: int = Field(..., description="산출 시세 (원)")
    price_source: str = Field(..., description="시세 출처")
    gap_amount: int = Field(..., description="시세 - 보증금 (원)")
    gap_ratio: float = Field(..., description="(시세 - 보증금) / 시세 × 100 (%)")
    risk_level: RiskLevelEnum = Field(
        ..., description="위험 등급: SAFE, CAUTION, DANGER, CRITICAL"
    )
    risk_description: str | None = Field(None, description="판정 근거 설명")
    insurance_eligible: bool | None = Field(
        None, description="보증보험 가입 요건 충족 여부 (NULL=미확인)"
    )
    insurance_ineligible_reasons: list[str] | None = Field(
        None, description="보증보험 미충족 사유"
    )
    is_stale: bool = Field(..., description="리포트가 7일 경과했는지 여부")
    created_at: datetime = Field(..., description="분석 시각 (UTC)")


class InsuranceReportData(BaseModel):
    """저장된 보증보험 분석 결과(GET 응답).

    UnderwaterRiskReport row의 insurance 컬럼만 노출한다. 보증보험 분석을
    한 번도 수행하지 않은 경우(insurance_eligible IS NULL)에는 null을 반환한다.
    """

    eligible: bool = Field(..., description="보증보험 가입 가능 여부")
    ineligible_reasons: list[IneligibleReasonData] = Field(
        default_factory=list, description="미충족 사유 목록"
    )
    is_stale: bool = Field(..., description="리포트가 7일 경과했는지 여부")
    created_at: datetime = Field(..., description="분석 시각 (UTC)")
