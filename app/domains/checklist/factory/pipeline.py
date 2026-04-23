"""체크리스트 항목 키 목록을 결정하는 팩토리 파이프라인."""

from __future__ import annotations

from app.models.enums import ContractTypeEnum, PropertyTypeEnum

from .area_rules import is_lease_report_target_area
from .context import NestContext
from .item_keys import (
    BALANCE_CHECK,
    BROKERAGE_FEE,
    BROKER_VERIFY,
    BUILDING_ANALYZE,
    BUILDING_ISSUE,
    CONTRACT_ANALYZE,
    CONTRACT_CHECK,
    CONTRACT_UPLOAD,
    DEPOSIT_INSURANCE,
    EMPTY_JEONSE_APT_OFFICE,
    EMPTY_JEONSE_DAGAGU,
    EMPTY_JEONSE_YEONLIP,
    FIXED_DATE,
    ILLEGAL_BUILDING,
    INSURANCE_CHECK_DAGAGU,
    INSURANCE_CHECK_OTHERS,
    LANDLORD_VERIFY,
    LEASE_REPORT,
    MANAGEMENT_FEE_CHECK,
    MOVE_IN,
    PHOTO,
    PROXY_AUTHORIZATION,
    PROXY_SEAL_VERIFY,
    REGISTRY_ANALYZE,
    REGISTRY_CHECK,
    REGISTRY_FINAL_ANALYZE,
    REGISTRY_FINAL_ISSUE,
    REGISTRY_ISSUE,
    REGISTRY_REANALYZE,
    REGISTRY_RECHECK,
    REGISTRY_REISSUE,
    RESIDENT_CHECK,
    TRUST_LANDLORD,
    UNPAID_TAX,
)

# 보증금/월세 기준 (만원 단위)
_LEASE_REPORT_DEPOSIT_THRESHOLD = 6000
_LEASE_REPORT_RENT_THRESHOLD = 30

# 깡통전세·보증보험 항목 (월세 계약 시 제거 대상)
_JEONSE_ONLY_KEYS = {
    EMPTY_JEONSE_DAGAGU,
    EMPTY_JEONSE_YEONLIP,
    EMPTY_JEONSE_APT_OFFICE,
    INSURANCE_CHECK_DAGAGU,
    INSURANCE_CHECK_OTHERS,
    DEPOSIT_INSURANCE,
}

# 선행 항목이 있는 키 → 초기 상태 LOCKED 대상
# 값은 list[str]로, 나열된 선행 항목이 모두 SUCCESS여야 잠금 해제됨
PREREQUISITE_MAP: dict[str, list[str]] = {
    # PRE
    REGISTRY_ANALYZE: [REGISTRY_ISSUE],
    INSURANCE_CHECK_DAGAGU: [REGISTRY_ISSUE, BUILDING_ISSUE],
    INSURANCE_CHECK_OTHERS: [REGISTRY_ISSUE, BUILDING_ISSUE],
    BUILDING_ANALYZE: [BUILDING_ISSUE],
    # CONTRACT
    REGISTRY_REANALYZE: [REGISTRY_REISSUE],
    CONTRACT_ANALYZE: [CONTRACT_UPLOAD],
    # POST
    REGISTRY_FINAL_ANALYZE: [REGISTRY_FINAL_ISSUE],
}


def _is_lease_report_amount_target(deposit: int, rent: int) -> bool:
    """보증금 6,000만 원 초과 또는 월세 30만 원 초과 여부를 판별한다."""
    return (
        deposit > _LEASE_REPORT_DEPOSIT_THRESHOLD or rent > _LEASE_REPORT_RENT_THRESHOLD
    )


def build_checklist_keys(context: NestContext) -> list[str]:
    """NestContext를 기반으로 체크리스트 항목 키 목록을 결정한다.

    Input:
        context (NestContext): 둥지 계약 정보

    Output:
        list[str]: 순서가 보장된 체크리스트 아이템 키 목록

    Exception:
        없음

    Description:
        4단계 파이프라인으로 항목을 결정한다.
        1. BaseBuilder    — 모든 주택 공통 항목
        2. TypeFilter     — property_type별 전용 항목 추가
        3. ContractFilter — 월세 계약이면 깡통전세·보증보험 항목 제거
        4. LawFilter      — 임대차신고제 대상 여부에 따라 항목 추가/교체
    """
    keys: list[str] = []

    # ── 1. BaseBuilder ────────────────────────────────────────────────────────
    # 계약 전 (PRE)
    keys += [
        REGISTRY_CHECK,
        REGISTRY_ISSUE,
        REGISTRY_ANALYZE,
        TRUST_LANDLORD,
        ILLEGAL_BUILDING,
        BUILDING_ISSUE,
        BUILDING_ANALYZE,
    ]
    # 계약 중 (CONTRACT)
    keys += [
        REGISTRY_RECHECK,
        REGISTRY_REISSUE,
        REGISTRY_REANALYZE,
        BROKERAGE_FEE,
        BROKER_VERIFY,
        LANDLORD_VERIFY,
        PROXY_AUTHORIZATION,
        PROXY_SEAL_VERIFY,
        UNPAID_TAX,
        CONTRACT_CHECK,
        CONTRACT_UPLOAD,
        CONTRACT_ANALYZE,
        MANAGEMENT_FEE_CHECK,
    ]
    # 계약 후 (POST)
    keys += [
        BALANCE_CHECK,
        REGISTRY_FINAL_ISSUE,
        REGISTRY_FINAL_ANALYZE,
        PHOTO,
    ]

    # ── 2. TypeFilter ─────────────────────────────────────────────────────────
    pt = context.property_type

    if pt == PropertyTypeEnum.DAGAGU:
        keys += [INSURANCE_CHECK_DAGAGU, EMPTY_JEONSE_DAGAGU]
        keys += [RESIDENT_CHECK]
        keys += [DEPOSIT_INSURANCE]
    elif pt == PropertyTypeEnum.VILLA:
        keys += [INSURANCE_CHECK_OTHERS, EMPTY_JEONSE_YEONLIP]
        keys += [DEPOSIT_INSURANCE]
    elif pt == PropertyTypeEnum.DETACHED:
        keys += [INSURANCE_CHECK_OTHERS, EMPTY_JEONSE_YEONLIP]
        keys += [RESIDENT_CHECK]
        keys += [DEPOSIT_INSURANCE]
    elif pt in (PropertyTypeEnum.APARTMENT, PropertyTypeEnum.OFFICETEL):
        keys += [INSURANCE_CHECK_OTHERS, EMPTY_JEONSE_APT_OFFICE]
        keys += [DEPOSIT_INSURANCE]

    # ── 3. ContractFilter ─────────────────────────────────────────────────────
    if context.contract_type == ContractTypeEnum.WOLSE:
        keys = [k for k in keys if k not in _JEONSE_ONLY_KEYS]

    # ── 4. LawFilter ──────────────────────────────────────────────────────────
    amount_target = _is_lease_report_amount_target(context.deposit, context.rent)
    area_target = is_lease_report_target_area(context.address_road)

    if amount_target and area_target:
        keys.append(LEASE_REPORT)
    else:
        keys += [MOVE_IN, FIXED_DATE]

    return keys
