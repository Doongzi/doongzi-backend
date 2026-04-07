"""체크리스트 아이템 키 상수 정의."""

from app.models.enums import StageEnum

# ── 계약 전 (PRE) ──────────────────────────────────────────────────────────────

INSURANCE_CHECK_DAGAGU = "INSURANCE_CHECK_DAGAGU"
"""다가구 보증보험 확인 (다가구 전용)"""

INSURANCE_CHECK_OTHERS = "INSURANCE_CHECK_OTHERS"
"""아파트·오피스텔·연립다세대·단독 보증보험 확인"""

TRUST_LANDLORD = "TRUST_LANDLORD"
"""신탁 등기 및 집주인 소유권 확인 (공통, 그룹)"""

REGISTRY_ISSUE = "REGISTRY_ISSUE"
"""등기부등본 발급 (TRUST_LANDLORD 하위)"""

REGISTRY_ANALYZE = "REGISTRY_ANALYZE"
"""등기부등본 분석 (TRUST_LANDLORD 하위)"""

EMPTY_JEONSE_DAGAGU = "EMPTY_JEONSE_DAGAGU"
"""다가구 깡통전세 분석 (다가구 전용)"""

EMPTY_JEONSE_YEONLIP = "EMPTY_JEONSE_YEONLIP"
"""연립다세대·단독 깡통전세 분석"""

EMPTY_JEONSE_APT_OFFICE = "EMPTY_JEONSE_APT_OFFICE"
"""아파트·오피스텔 깡통전세 분석"""

ILLEGAL_BUILDING = "ILLEGAL_BUILDING"
"""불법·위반 건축물 확인 (공통, 그룹)"""

BUILDING_ISSUE = "BUILDING_ISSUE"
"""건축물대장 발급 (ILLEGAL_BUILDING 하위)"""

BUILDING_ANALYZE = "BUILDING_ANALYZE"
"""건축물대장 분석 (ILLEGAL_BUILDING 하위)"""

# ── 계약 중 (CONTRACT) ─────────────────────────────────────────────────────────

REGISTRY_REISSUE = "REGISTRY_REISSUE"
"""등기부등본 재발급 (공통)"""

REGISTRY_RECHECK = "REGISTRY_RECHECK"
"""등기부등본 재확인 (공통, REGISTRY_REISSUE 이후)"""

BROKERAGE_FEE = "BROKERAGE_FEE"
"""중개 수수료 확인"""

BROKER_VERIFY = "BROKER_VERIFY"
"""공인중개사 자격 확인"""

LANDLORD_VERIFY = "LANDLORD_VERIFY"
"""집주인 신분증 확인 (그룹)"""

PROXY_AUTHORIZATION = "PROXY_AUTHORIZATION"
"""대리인 위임장 확인 (LANDLORD_VERIFY 하위)"""

PROXY_SEAL_VERIFY = "PROXY_SEAL_VERIFY"
"""인감증명서 확인 (LANDLORD_VERIFY 하위)"""

UNPAID_TAX = "UNPAID_TAX"
"""미납 세금 확인"""

RESIDENT_CHECK = "RESIDENT_CHECK"
"""선순위 세입자 확인 (단독·다가구 전용)"""

CONTRACT_UPLOAD = "CONTRACT_UPLOAD"
"""계약서 초안 검토 (그룹)"""

CONTRACT_CHECK = "CONTRACT_CHECK"
"""독소조항·특약 확인 (CONTRACT_UPLOAD 하위)"""

MANAGEMENT_FEE_CHECK = "MANAGEMENT_FEE_CHECK"
"""관리비 내역 확인"""

# ── 계약 후 (POST) ─────────────────────────────────────────────────────────────

BALANCE_CHECK = "BALANCE_CHECK"
"""잔금 전 최종 점검 (공통)"""

PHOTO = "PHOTO"
"""입주 전 사진 촬영 (공통)"""

LEASE_REPORT = "LEASE_REPORT"
"""임대차신고 (임대차신고 대상자 전용, 단일 버튼)"""

MOVE_IN = "MOVE_IN"
"""전입신고 (임대차신고 비대상자 전용)"""

FIXED_DATE = "FIXED_DATE"
"""확정일자 (임대차신고 비대상자 전용)"""

DEPOSIT_INSURANCE = "DEPOSIT_INSURANCE"
"""전세보증금 반환보증 (전세 전용)"""

# ---------------------------------------------------------------------------
# item_key → stage 매핑
# ---------------------------------------------------------------------------

# 하위 항목을 포함하는 그룹 키 — progress 집계에서 제외
GROUP_KEYS: frozenset[str] = frozenset(
    {
        TRUST_LANDLORD,
        ILLEGAL_BUILDING,
        LANDLORD_VERIFY,
        CONTRACT_UPLOAD,
    }
)

ITEM_KEY_STAGE_MAP: dict[str, StageEnum] = {
    # PRE
    INSURANCE_CHECK_DAGAGU: StageEnum.PRE,
    INSURANCE_CHECK_OTHERS: StageEnum.PRE,
    TRUST_LANDLORD: StageEnum.PRE,
    REGISTRY_ISSUE: StageEnum.PRE,
    REGISTRY_ANALYZE: StageEnum.PRE,
    EMPTY_JEONSE_DAGAGU: StageEnum.PRE,
    EMPTY_JEONSE_YEONLIP: StageEnum.PRE,
    EMPTY_JEONSE_APT_OFFICE: StageEnum.PRE,
    ILLEGAL_BUILDING: StageEnum.PRE,
    BUILDING_ISSUE: StageEnum.PRE,
    BUILDING_ANALYZE: StageEnum.PRE,
    # CONTRACT
    REGISTRY_REISSUE: StageEnum.CONTRACT,
    REGISTRY_RECHECK: StageEnum.CONTRACT,
    BROKERAGE_FEE: StageEnum.CONTRACT,
    BROKER_VERIFY: StageEnum.CONTRACT,
    LANDLORD_VERIFY: StageEnum.CONTRACT,
    PROXY_AUTHORIZATION: StageEnum.CONTRACT,
    PROXY_SEAL_VERIFY: StageEnum.CONTRACT,
    UNPAID_TAX: StageEnum.CONTRACT,
    RESIDENT_CHECK: StageEnum.CONTRACT,
    CONTRACT_UPLOAD: StageEnum.CONTRACT,
    CONTRACT_CHECK: StageEnum.CONTRACT,
    MANAGEMENT_FEE_CHECK: StageEnum.CONTRACT,
    # POST
    BALANCE_CHECK: StageEnum.POST,
    PHOTO: StageEnum.POST,
    LEASE_REPORT: StageEnum.POST,
    MOVE_IN: StageEnum.POST,
    FIXED_DATE: StageEnum.POST,
    DEPOSIT_INSURANCE: StageEnum.POST,
}
