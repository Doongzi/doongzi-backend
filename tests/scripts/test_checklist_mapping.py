"""
seed_checklist.py의 ITEM_SEEDS 매핑 검증 테스트 (DB 불필요)

주택 유형별로 올바른 항목이 생성되는지 확인합니다.
"""

import pytest
from app.models.enums import PropertyTypeEnum, StageEnum, PriorityEnum
from scripts.seed_checklist import ITEM_SEEDS, PROPERTY_TYPE_SEEDS


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

ALL_TYPES = list(PropertyTypeEnum)
TYPE_LABEL = {code: name for code, name in PROPERTY_TYPE_SEEDS}


def items_for_type(pt: PropertyTypeEnum):
    return [s for s in ITEM_SEEDS if s.applies_to is None or pt in s.applies_to]


# ---------------------------------------------------------------------------
# 기본 구조 검증
# ---------------------------------------------------------------------------


def test_item_seeds_not_empty():
    assert len(ITEM_SEEDS) > 0


def test_no_duplicate_keys():
    keys = [s.key for s in ITEM_SEEDS]
    duplicates = [k for k in keys if keys.count(k) > 1]
    assert duplicates == [], f"중복 key: {duplicates}"


def test_no_duplicate_title_stage():
    pairs = [(s.title, s.stage) for s in ITEM_SEEDS]
    duplicates = [p for p in pairs if pairs.count(p) > 1]
    assert duplicates == [], f"title+stage 중복: {duplicates}"


def test_all_items_have_valid_stage():
    for seed in ITEM_SEEDS:
        assert seed.stage in (StageEnum.PRE, StageEnum.CONTRACT, StageEnum.POST), (
            f"[{seed.key}] 잘못된 stage: {seed.stage}"
        )


def test_all_items_have_valid_priority():
    for seed in ITEM_SEEDS:
        assert seed.priority in (
            PriorityEnum.REQUIRED,
            PriorityEnum.RECOMMENDED,
            PriorityEnum.OPTIONAL,
        ), f"[{seed.key}] 잘못된 priority: {seed.priority}"


def test_grouping_fields_in_content():
    """is_group, parent_key가 content JSONB에 포함되어야 한다."""
    for seed in ITEM_SEEDS:
        content = seed.content
        assert "is_group" in content, f"[{seed.key}] content에 is_group 없음"
        assert "parent_key" in content, f"[{seed.key}] content에 parent_key 없음"


def test_applies_to_contains_valid_types():
    for seed in ITEM_SEEDS:
        if seed.applies_to is not None:
            for pt in seed.applies_to:
                assert pt in ALL_TYPES, (
                    f"[{seed.key}] applies_to에 알 수 없는 유형: {pt}"
                )


def test_no_title_with_in_gyeong_u():
    """'인 경우' 문구가 title에 없어야 한다."""
    violations = [s for s in ITEM_SEEDS if "인 경우" in s.title]
    assert violations == [], (
        f"title에 '인 경우' 문구가 남아 있는 항목: {[s.key for s in violations]}"
    )


# ---------------------------------------------------------------------------
# 그룹 구조 검증
# ---------------------------------------------------------------------------

EXPECTED_GROUPS = {
    "registry_analyze": {"registry_analyze_trust", "registry_analyze_landlord"},
    "illegal_building": {"building_issue", "building_analyze"},
    "landlord_verify": {"proxy_authorization", "proxy_seal_verify"},
    "contract_draft": {"contract_toxic"},
    "lease_report": {"lease_report_eligible", "lease_report_submit", "fixed_date"},
}


def test_group_count():
    groups = [s for s in ITEM_SEEDS if s.is_group]
    assert len(groups) == len(EXPECTED_GROUPS), (
        f"그룹 수 불일치. 예상 {len(EXPECTED_GROUPS)}, 실제 {len(groups)}"
    )


def test_group_parent_keys_exist():
    group_keys = {s.key for s in ITEM_SEEDS if s.is_group}
    for child in ITEM_SEEDS:
        if child.parent_key:
            assert child.parent_key in group_keys, (
                f"[{child.key}] parent_key={child.parent_key} 가 그룹에 없음"
            )


@pytest.mark.parametrize("parent_key,expected_children", EXPECTED_GROUPS.items())
def test_group_children(parent_key, expected_children):
    actual = {s.key for s in ITEM_SEEDS if s.parent_key == parent_key}
    assert actual == expected_children, (
        f"[{parent_key}] 자식 불일치. 예상={expected_children}, 실제={actual}"
    )


def test_insurance_check_parent_removed():
    """insurance_check 부모 항목이 제거되어야 한다."""
    keys = [s.key for s in ITEM_SEEDS]
    assert "insurance_check" not in keys, "insurance_check 부모 항목이 남아 있음"


def test_empty_jeonse_parent_removed():
    """empty_jeonse 부모 항목이 제거되어야 한다."""
    keys = [s.key for s in ITEM_SEEDS]
    assert "empty_jeonse" not in keys, "empty_jeonse 부모 항목이 남아 있음"


def test_non_lease_report_group_removed():
    """non_lease_report_group 중간 그룹이 제거되어야 한다."""
    keys = [s.key for s in ITEM_SEEDS]
    assert "non_lease_report_group" not in keys, "non_lease_report_group이 남아 있음"


def test_fixed_date_under_lease_report():
    """fixed_date는 lease_report 그룹 하위에 있어야 한다."""
    seed = next(s for s in ITEM_SEEDS if s.key == "fixed_date")
    assert seed.parent_key == "lease_report"


# ---------------------------------------------------------------------------
# 주택 유형별 매핑 검증
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pt", ALL_TYPES, ids=[pt.value for pt in ALL_TYPES])
def test_each_type_has_items(pt):
    items = items_for_type(pt)
    assert len(items) > 0, f"{pt.value}에 매핑된 항목 없음"


@pytest.mark.parametrize("pt", ALL_TYPES, ids=[pt.value for pt in ALL_TYPES])
def test_each_type_has_all_stages(pt):
    items = items_for_type(pt)
    stages = {s.stage for s in items}
    assert StageEnum.PRE in stages, f"{pt.value}: 계약 전 항목 없음"
    assert StageEnum.CONTRACT in stages, f"{pt.value}: 계약 중 항목 없음"
    assert StageEnum.POST in stages, f"{pt.value}: 계약 후 항목 없음"


@pytest.mark.parametrize("pt", ALL_TYPES, ids=[pt.value for pt in ALL_TYPES])
def test_each_type_has_required_items(pt):
    items = items_for_type(pt)
    required = [s for s in items if s.priority == PriorityEnum.REQUIRED]
    assert len(required) > 0, f"{pt.value}: 필수(REQUIRED) 항목 없음"


# ---------------------------------------------------------------------------
# 유형 한정(applies_to) 항목 검증
# ---------------------------------------------------------------------------


def test_resident_check_only_for_detached_and_multi_family():
    seed = next(s for s in ITEM_SEEDS if s.key == "resident_check")
    assert seed.applies_to is not None
    assert set(seed.applies_to) == {
        PropertyTypeEnum.DETACHED,
        PropertyTypeEnum.MULTI_FAMILY,
    }, "resident_check는 단독·다가구에만 적용되어야 함"


def test_resident_check_not_in_apartment_officetel_villa():
    seed = next(s for s in ITEM_SEEDS if s.key == "resident_check")
    for pt in (
        PropertyTypeEnum.APARTMENT,
        PropertyTypeEnum.OFFICETEL,
        PropertyTypeEnum.VILLA,
    ):
        assert pt not in seed.applies_to, (
            f"resident_check가 {pt.value}에 포함되어서는 안 됨"
        )


def test_insurance_check_dagagu_only_for_multi_family():
    seed = next(s for s in ITEM_SEEDS if s.key == "insurance_check_dagagu")
    assert seed.applies_to == [PropertyTypeEnum.MULTI_FAMILY]


def test_insurance_check_dagagu_has_buttons():
    """부모에서 흡수한 보증보험 버튼이 있어야 한다."""
    seed = next(s for s in ITEM_SEEDS if s.key == "insurance_check_dagagu")
    action_ids = [b.get("action_id") for b in seed.buttons]
    assert "insurance" in action_ids, "insurance_check_dagagu에 보증보험 확인 버튼 없음"


def test_insurance_check_others_has_buttons():
    seed = next(s for s in ITEM_SEEDS if s.key == "insurance_check_others")
    action_ids = [b.get("action_id") for b in seed.buttons]
    assert "insurance" in action_ids, "insurance_check_others에 보증보험 확인 버튼 없음"


def test_empty_jeonse_apt_office_applies_to():
    seed = next(s for s in ITEM_SEEDS if s.key == "empty_jeonse_apt_office")
    assert set(seed.applies_to) == {
        PropertyTypeEnum.APARTMENT,
        PropertyTypeEnum.OFFICETEL,
    }


def test_empty_jeonse_yeonlip_includes_detached():
    """연립다세대 깡통전세 항목이 단독주택도 커버해야 한다."""
    seed = next(s for s in ITEM_SEEDS if s.key == "empty_jeonse_yeonlip")
    assert PropertyTypeEnum.DETACHED in seed.applies_to, (
        "empty_jeonse_yeonlip에 DETACHED가 포함되어야 함"
    )
    assert PropertyTypeEnum.VILLA in seed.applies_to


def test_empty_jeonse_dagagu_applies_to():
    seed = next(s for s in ITEM_SEEDS if s.key == "empty_jeonse_dagagu")
    assert seed.applies_to == [PropertyTypeEnum.MULTI_FAMILY]


def test_all_types_have_empty_jeonse_coverage():
    """모든 주거용 주택 유형에 깡통전세 분석 항목이 하나 이상 있어야 한다.

    OTHERS(기타)는 비주거용 건축물로 깡통전세 분석 대상이 아니므로 제외합니다.
    """
    jeonse_keys = {
        "empty_jeonse_dagagu",
        "empty_jeonse_yeonlip",
        "empty_jeonse_apt_office",
    }
    jeonse_seeds = [s for s in ITEM_SEEDS if s.key in jeonse_keys]
    residential_types = [pt for pt in ALL_TYPES if pt != PropertyTypeEnum.OTHERS]
    for pt in residential_types:
        covered = any(s.applies_to is None or pt in s.applies_to for s in jeonse_seeds)
        assert covered, f"{pt.value}에 깡통전세 분석 항목 없음"


# ---------------------------------------------------------------------------
# unpaid_tax 우선순위·제목 검증
# ---------------------------------------------------------------------------


def test_unpaid_tax_priority_is_recommended():
    seed = next(s for s in ITEM_SEEDS if s.key == "unpaid_tax")
    assert seed.priority == PriorityEnum.RECOMMENDED, "unpaid_tax는 RECOMMENDED여야 함"


def test_unpaid_tax_title_has_no_optional_suffix():
    seed = next(s for s in ITEM_SEEDS if s.key == "unpaid_tax")
    assert "(선택)" not in seed.title, "unpaid_tax 제목에 '(선택)' 문구가 남아 있음"


# ---------------------------------------------------------------------------
# 다가구가 가장 많은 항목을 가지는지 검증
# ---------------------------------------------------------------------------


def test_multi_family_has_most_items():
    counts = {pt: len(items_for_type(pt)) for pt in ALL_TYPES}
    max_count = max(counts.values())
    assert counts[PropertyTypeEnum.MULTI_FAMILY] == max_count, (
        f"다가구가 최다 항목이어야 함. 실제: {counts}"
    )
