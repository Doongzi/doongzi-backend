"""체크리스트 팩토리 파이프라인 단위 테스트."""

from app.domains.checklist.factory.context import NestContext
from app.domains.checklist.factory.item_keys import (
    BALANCE_CHECK,
    BROKERAGE_FEE,
    BROKER_VERIFY,
    BUILDING_ANALYZE,
    BUILDING_ISSUE,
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
    REGISTRY_ISSUE,
    REGISTRY_RECHECK,
    REGISTRY_REISSUE,
    RESIDENT_CHECK,
    TRUST_LANDLORD,
    UNPAID_TAX,
)
from app.domains.checklist.factory.pipeline import build_checklist_keys
from app.models.enums import ContractTypeEnum, PropertyTypeEnum

_SEOUL = "서울특별시 마포구 월드컵북로 1"
_COUNTY = "전라남도 고흥군 고흥읍 중앙로 1"  # 임대차신고 비대상 (지방 도의 군)

BASE_COMMON_KEYS = {
    TRUST_LANDLORD,
    REGISTRY_ISSUE,
    REGISTRY_ANALYZE,
    ILLEGAL_BUILDING,
    BUILDING_ISSUE,
    BUILDING_ANALYZE,
    REGISTRY_REISSUE,
    REGISTRY_RECHECK,
    BROKERAGE_FEE,
    BROKER_VERIFY,
    LANDLORD_VERIFY,
    PROXY_AUTHORIZATION,
    PROXY_SEAL_VERIFY,
    UNPAID_TAX,
    CONTRACT_UPLOAD,
    CONTRACT_CHECK,
    MANAGEMENT_FEE_CHECK,
    BALANCE_CHECK,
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
