"""체크리스트 팩토리 파이프라인 단위 테스트."""

from app.domains.checklist.factory.context import NestContext
from app.domains.checklist.factory.item_keys import (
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
from app.domains.checklist.factory.pipeline import (
    PREREQUISITE_MAP,
    build_checklist_keys,
)
from app.models.enums import ContractTypeEnum, PropertyTypeEnum

_SEOUL = "서울특별시 마포구 월드컵북로 1"
_COUNTY = "전라남도 고흥군 고흥읍 중앙로 1"  # 임대차신고 비대상 (지방 도의 군)

BASE_COMMON_KEYS = {
    # PRE
    REGISTRY_CHECK,
    REGISTRY_ISSUE,
    REGISTRY_ANALYZE,
    TRUST_LANDLORD,
    ILLEGAL_BUILDING,
    BUILDING_ISSUE,
    BUILDING_ANALYZE,
    # CONTRACT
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
    # POST
    BALANCE_CHECK,
    REGISTRY_FINAL_ISSUE,
    REGISTRY_FINAL_ANALYZE,
    PHOTO,
}


class TestBaseCommonKeys:
    """모든 케이스에 공통 항목이 포함되어야 한다."""

    def test_common_keys_always_present(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert BASE_COMMON_KEYS.issubset(keys)


class TestTypeFilter:
    def test_apartment_jeonse(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert INSURANCE_CHECK_OTHERS in keys
        assert EMPTY_JEONSE_APT_OFFICE in keys
        assert DEPOSIT_INSURANCE in keys
        assert INSURANCE_CHECK_DAGAGU not in keys
        assert EMPTY_JEONSE_DAGAGU not in keys
        assert RESIDENT_CHECK not in keys

    def test_officetel_jeonse(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.OFFICETEL,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert INSURANCE_CHECK_OTHERS in keys
        assert EMPTY_JEONSE_APT_OFFICE in keys
        assert DEPOSIT_INSURANCE in keys

    def test_villa_jeonse(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.VILLA,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert INSURANCE_CHECK_OTHERS in keys
        assert EMPTY_JEONSE_YEONLIP in keys
        assert DEPOSIT_INSURANCE in keys
        assert RESIDENT_CHECK not in keys

    def test_detached_jeonse(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.DETACHED,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert INSURANCE_CHECK_OTHERS in keys
        assert EMPTY_JEONSE_YEONLIP in keys
        assert RESIDENT_CHECK in keys
        assert DEPOSIT_INSURANCE in keys

    def test_dagagu_jeonse(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.DAGAGU,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert INSURANCE_CHECK_DAGAGU in keys
        assert EMPTY_JEONSE_DAGAGU in keys
        assert RESIDENT_CHECK in keys
        assert DEPOSIT_INSURANCE in keys
        assert INSURANCE_CHECK_OTHERS not in keys


class TestContractFilter:
    """월세 계약은 깡통전세·보증보험 항목이 제거되어야 한다."""

    def test_wolse_excludes_jeonse_items_apartment(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.WOLSE,
            deposit=3000,
            rent=50,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert EMPTY_JEONSE_APT_OFFICE not in keys
        assert INSURANCE_CHECK_OTHERS not in keys
        assert DEPOSIT_INSURANCE not in keys

    def test_wolse_excludes_jeonse_items_dagagu(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.DAGAGU,
            contract_type=ContractTypeEnum.WOLSE,
            deposit=3000,
            rent=50,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert INSURANCE_CHECK_DAGAGU not in keys
        assert EMPTY_JEONSE_DAGAGU not in keys
        assert DEPOSIT_INSURANCE not in keys
        # 월세여도 선순위 세입자 확인은 유지
        assert RESIDENT_CHECK in keys

    def test_jeonse_retains_jeonse_items(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.VILLA,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert DEPOSIT_INSURANCE in keys
        assert EMPTY_JEONSE_YEONLIP in keys


class TestLawFilter:
    """임대차신고제 대상 여부에 따라 LEASE_REPORT 또는 MOVE_IN/FIXED_DATE가 결정된다."""

    def test_lease_report_target_area_and_amount(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=7000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert LEASE_REPORT in keys
        assert MOVE_IN not in keys
        assert FIXED_DATE not in keys

    def test_lease_report_excluded_county(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.DETACHED,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=7000,
            rent=0,
            address_road=_COUNTY,
        )
        keys = set(build_checklist_keys(ctx))
        assert LEASE_REPORT not in keys
        assert MOVE_IN in keys
        assert FIXED_DATE in keys

    def test_lease_report_below_amount_threshold(self):
        """금액 기준 미달이면 지역에 관계없이 비대상."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=5000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert LEASE_REPORT not in keys
        assert MOVE_IN in keys
        assert FIXED_DATE in keys

    def test_lease_report_high_rent_triggers(self):
        """월세 30만 원 초과이면 보증금 무관하게 임대차신고 대상."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.OFFICETEL,
            contract_type=ContractTypeEnum.WOLSE,
            deposit=0,
            rent=31,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert LEASE_REPORT in keys
        assert MOVE_IN not in keys

    def test_gyeonggi_gun_is_lease_report_target(self):
        """경기도 군 지역은 수도권 전역 규칙으로 임대차신고 대상이다."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.DETACHED,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=7000,
            rent=0,
            address_road="경기도 양평군 양평읍 중앙로 1",
        )
        keys = set(build_checklist_keys(ctx))
        assert LEASE_REPORT in keys
        assert MOVE_IN not in keys

    def test_no_duplicate_keys(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.DAGAGU,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = build_checklist_keys(ctx)
        assert len(keys) == len(set(keys))


class TestNewKeys:
    """이번 리팩토링에서 추가된 신규 item_key 항목이 파이프라인에 포함되어야 한다."""

    def test_registry_reanalize_always_present(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert REGISTRY_REANALYZE in keys

    def test_contract_analyze_always_present(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.VILLA,
            contract_type=ContractTypeEnum.WOLSE,
            deposit=3000,
            rent=50,
            address_road=_SEOUL,
        )
        keys = set(build_checklist_keys(ctx))
        assert CONTRACT_ANALYZE in keys

    def test_registry_final_issue_always_present(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.OFFICETEL,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_COUNTY,
        )
        keys = set(build_checklist_keys(ctx))
        assert REGISTRY_FINAL_ISSUE in keys

    def test_registry_final_analize_always_present(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.DETACHED,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_COUNTY,
        )
        keys = set(build_checklist_keys(ctx))
        assert REGISTRY_FINAL_ANALYZE in keys

    def test_new_keys_in_correct_order(self):
        """신규 키의 파이프라인 순서: RECHECK → REISSUE → REANALYZE, CONTRACT_CHECK → UPLOAD → ANALYZE, BALANCE_CHECK → FINAL_ISSUE → FINAL_ANALYZE."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        keys = build_checklist_keys(ctx)
        idx = {k: i for i, k in enumerate(keys)}
        assert idx[REGISTRY_RECHECK] < idx[REGISTRY_REISSUE] < idx[REGISTRY_REANALYZE]
        assert idx[CONTRACT_CHECK] < idx[CONTRACT_UPLOAD] < idx[CONTRACT_ANALYZE]
        assert (
            idx[BALANCE_CHECK] < idx[REGISTRY_FINAL_ISSUE] < idx[REGISTRY_FINAL_ANALYZE]
        )


class TestPrerequisiteMap:
    """PREREQUISITE_MAP이 의존 관계를 올바르게 정의해야 한다."""

    def test_registry_analyze_requires_registry_issue(self):
        assert REGISTRY_ISSUE in PREREQUISITE_MAP[REGISTRY_ANALYZE]

    def test_insurance_check_others_requires_registry_issue_and_building_issue(self):
        assert REGISTRY_ISSUE in PREREQUISITE_MAP[INSURANCE_CHECK_OTHERS]
        assert BUILDING_ISSUE in PREREQUISITE_MAP[INSURANCE_CHECK_OTHERS]

    def test_insurance_check_dagagu_requires_registry_issue_and_building_issue(self):
        assert REGISTRY_ISSUE in PREREQUISITE_MAP[INSURANCE_CHECK_DAGAGU]
        assert BUILDING_ISSUE in PREREQUISITE_MAP[INSURANCE_CHECK_DAGAGU]

    def test_building_analyze_requires_building_issue(self):
        assert BUILDING_ISSUE in PREREQUISITE_MAP[BUILDING_ANALYZE]

    def test_registry_reanalize_requires_registry_reissue(self):
        assert REGISTRY_REISSUE in PREREQUISITE_MAP[REGISTRY_REANALYZE]

    def test_contract_analyze_requires_contract_upload(self):
        assert CONTRACT_UPLOAD in PREREQUISITE_MAP[CONTRACT_ANALYZE]

    def test_registry_final_analize_requires_registry_final_issue(self):
        assert REGISTRY_FINAL_ISSUE in PREREQUISITE_MAP[REGISTRY_FINAL_ANALYZE]

    def test_no_self_reference(self):
        """어떤 항목도 자기 자신을 선행 조건으로 가질 수 없다."""
        for key, prereqs in PREREQUISITE_MAP.items():
            for prereq in prereqs:
                assert key != prereq, f"{key}이 자기 자신을 선행 조건으로 참조합니다."

    def test_all_prerequisites_are_valid_keys(self):
        """선행 항목 값이 모두 실제 파이프라인에 존재하는 item_key여야 한다."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.DAGAGU,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        all_keys = set(build_checklist_keys(ctx))
        for dependent, prereqs in PREREQUISITE_MAP.items():
            for prereq in prereqs:
                assert prereq in all_keys, (
                    f"PREREQUISITE_MAP[{dependent}]의 선행 항목 '{prereq}'이 파이프라인에 없습니다."
                )


class TestInitialStatus:
    """PREREQUISITE_MAP 기준 초기 상태(LOCKED/TODO) 결정 로직을 검증한다."""

    def _build_initial_statuses(self, ctx: NestContext) -> dict[str, str]:
        """build_checklist_keys + PREREQUISITE_MAP으로 초기 상태 맵을 생성한다."""
        keys = build_checklist_keys(ctx)
        keys_set = set(keys)
        return {
            key: (
                "LOCKED"
                if any(p in keys_set for p in PREREQUISITE_MAP.get(key, []))
                else "TODO"
            )
            for key in keys
        }

    def test_registry_analyze_initially_locked(self):
        """REGISTRY_ANALYZE는 REGISTRY_ISSUE(선행)가 TODO이면 LOCKED이어야 한다."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert statuses[REGISTRY_ANALYZE] == "LOCKED"

    def test_registry_issue_initially_todo(self):
        """선행 조건이 없는 항목은 TODO이어야 한다."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert statuses[REGISTRY_ISSUE] == "TODO"

    def test_building_analyze_initially_locked(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.VILLA,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert statuses[BUILDING_ANALYZE] == "LOCKED"

    def test_registry_reanalize_initially_locked(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert statuses[REGISTRY_REANALYZE] == "LOCKED"

    def test_contract_analyze_initially_locked(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert statuses[CONTRACT_ANALYZE] == "LOCKED"

    def test_registry_final_analize_initially_locked(self):
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert statuses[REGISTRY_FINAL_ANALYZE] == "LOCKED"

    def test_registry_final_issue_initially_todo(self):
        """REGISTRY_FINAL_ISSUE는 선행 조건이 없으므로 TODO이어야 한다."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.JEONSE,
            deposit=10000,
            rent=0,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert statuses[REGISTRY_FINAL_ISSUE] == "TODO"

    def test_wolse_excluded_items_not_in_statuses(self):
        """월세에서 제외된 항목은 초기 상태 맵에 없어야 한다."""
        ctx = NestContext(
            property_type=PropertyTypeEnum.APARTMENT,
            contract_type=ContractTypeEnum.WOLSE,
            deposit=3000,
            rent=50,
            address_road=_SEOUL,
        )
        statuses = self._build_initial_statuses(ctx)
        assert INSURANCE_CHECK_OTHERS not in statuses
        assert EMPTY_JEONSE_APT_OFFICE not in statuses
        assert DEPOSIT_INSURANCE not in statuses
