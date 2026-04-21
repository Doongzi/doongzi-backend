"""깡통전세 위험도 분석 서비스 단위 테스트.

can_service.py의 순수 함수들과 비즈니스 로직을 테스트합니다.
"""

from __future__ import annotations


from app.domains.checklist.services.can_service import (
    _calculate_risk_level,
    _calculate_thresholds,
    _generate_risk_description,
    _is_dagagu,
    _property_to_housing,
    COMBINED_RATIO_CAUTION,
    COMBINED_RATIO_DANGER,
    COMBINED_RATIO_SAFE,
)
from app.domains.checklist.services.report_storage import (
    GAP_RATIO_CAUTION,
    GAP_RATIO_DANGER,
    GAP_RATIO_SAFE,
)
from app.domains.price.enums import HousingType
from app.models.enums import PropertyTypeEnum, RiskLevelEnum


# ---------------------------------------------------------------------------
# _property_to_housing 테스트
# ---------------------------------------------------------------------------


class TestPropertyToHousing:
    """PropertyTypeEnum → HousingType 변환 테스트."""

    def test_apartment_maps_to_apartment(self) -> None:
        assert _property_to_housing(PropertyTypeEnum.APARTMENT) == HousingType.APARTMENT

    def test_officetel_maps_to_officetel(self) -> None:
        assert _property_to_housing(PropertyTypeEnum.OFFICETEL) == HousingType.OFFICETEL

    def test_villa_maps_to_villa(self) -> None:
        assert _property_to_housing(PropertyTypeEnum.VILLA) == HousingType.VILLA

    def test_detached_maps_to_detached(self) -> None:
        assert _property_to_housing(PropertyTypeEnum.DETACHED) == HousingType.DETACHED

    def test_dagagu_maps_to_dagagu(self) -> None:
        assert _property_to_housing(PropertyTypeEnum.DAGAGU) == HousingType.DAGAGU


# ---------------------------------------------------------------------------
# _is_dagagu 테스트
# ---------------------------------------------------------------------------


class TestIsDagagu:
    """다가구 주택 판별 테스트."""

    def test_dagagu_returns_true(self) -> None:
        assert _is_dagagu(PropertyTypeEnum.DAGAGU) is True

    def test_apartment_returns_false(self) -> None:
        assert _is_dagagu(PropertyTypeEnum.APARTMENT) is False

    def test_villa_returns_false(self) -> None:
        assert _is_dagagu(PropertyTypeEnum.VILLA) is False


# ---------------------------------------------------------------------------
# _calculate_risk_level 테스트
# ---------------------------------------------------------------------------


class TestCalculateRiskLevel:
    """위험 등급 판정 테스트 (gap_ratio % 기반, ERD 정의)."""

    def test_safe_at_threshold(self) -> None:
        """gap_ratio ≥ 30% 은 SAFE."""
        assert _calculate_risk_level(30.0) == RiskLevelEnum.SAFE
        assert _calculate_risk_level(50.0) == RiskLevelEnum.SAFE
        assert _calculate_risk_level(100.0) == RiskLevelEnum.SAFE

    def test_caution_range(self) -> None:
        """20% ≤ gap_ratio < 30% 은 CAUTION."""
        assert _calculate_risk_level(29.99) == RiskLevelEnum.CAUTION
        assert _calculate_risk_level(25.0) == RiskLevelEnum.CAUTION
        assert _calculate_risk_level(20.0) == RiskLevelEnum.CAUTION

    def test_danger_range(self) -> None:
        """0% < gap_ratio < 20% 은 DANGER."""
        assert _calculate_risk_level(19.99) == RiskLevelEnum.DANGER
        assert _calculate_risk_level(10.0) == RiskLevelEnum.DANGER
        assert _calculate_risk_level(0.01) == RiskLevelEnum.DANGER

    def test_critical_at_or_below_zero(self) -> None:
        """gap_ratio ≤ 0% 은 CRITICAL (깡통전세)."""
        assert _calculate_risk_level(0.0) == RiskLevelEnum.CRITICAL
        assert _calculate_risk_level(-5.0) == RiskLevelEnum.CRITICAL
        assert _calculate_risk_level(-50.0) == RiskLevelEnum.CRITICAL

    def test_gap_ratio_thresholds(self) -> None:
        """gap_ratio 임계값 상수."""
        assert GAP_RATIO_SAFE == 30.0
        assert GAP_RATIO_CAUTION == 20.0
        assert GAP_RATIO_DANGER == 0.0

    def test_combined_ratio_thresholds(self) -> None:
        """결합비율 상수 (_calculate_thresholds 전용, 역산 가이드)."""
        assert COMBINED_RATIO_SAFE == 0.7
        assert COMBINED_RATIO_CAUTION == 0.8
        assert COMBINED_RATIO_DANGER == 0.9


# ---------------------------------------------------------------------------
# _generate_risk_description 테스트
# ---------------------------------------------------------------------------


class TestGenerateRiskDescription:
    """위험 설명 문구 생성 테스트."""

    def test_description_with_senior_claim(self) -> None:
        """선순위채권이 있을 때 설명 문구 확인."""
        desc = _generate_risk_description(
            risk_level=RiskLevelEnum.SAFE,
            risk_ratio=0.6,
            deposit=300_000_000,
            estimated_price=500_000_000,
            prior_lien_total=50_000_000,
        )

        assert "선순위채권" in desc
        assert "50,000,000원" in desc
        assert "300,000,000원" in desc
        assert "500,000,000원" in desc
        assert "60.0%" in desc
        assert "안전" in desc

    def test_description_without_senior_claim(self) -> None:
        """선순위채권이 없을 때 설명 문구 확인."""
        desc = _generate_risk_description(
            risk_level=RiskLevelEnum.SAFE,
            risk_ratio=0.6,
            deposit=300_000_000,
            estimated_price=500_000_000,
            prior_lien_total=0,
        )

        assert "선순위채권" not in desc
        assert "보증금" in desc
        assert "60.0%" in desc

    def test_description_critical_level(self) -> None:
        """CRITICAL 등급일 때 '심각' 문구 확인."""
        desc = _generate_risk_description(
            risk_level=RiskLevelEnum.CRITICAL,
            risk_ratio=1.2,
            deposit=500_000_000,
            estimated_price=400_000_000,
            prior_lien_total=0,
        )

        assert "심각" in desc

    def test_description_danger_level(self) -> None:
        """DANGER 등급일 때 '위험' 문구 확인."""
        desc = _generate_risk_description(
            risk_level=RiskLevelEnum.DANGER,
            risk_ratio=0.85,
            deposit=400_000_000,
            estimated_price=500_000_000,
            prior_lien_total=0,
        )

        assert "위험" in desc


# ---------------------------------------------------------------------------
# _calculate_thresholds 테스트
# ---------------------------------------------------------------------------


class TestCalculateThresholds:
    """선순위채권 역산 테스트."""

    def test_thresholds_calculation(self) -> None:
        """역산 임계값이 올바르게 계산되는지 확인."""
        # 시세 5억, 보증금 2억
        # safe_max = 5억 * 0.7 - 2억 = 3.5억 - 2억 = 1.5억
        # caution_max = 5억 * 0.8 - 2억 = 4억 - 2억 = 2억
        # danger_max = 5억 * 0.9 - 2억 = 4.5억 - 2억 = 2.5억
        threshold = _calculate_thresholds(
            estimated_price=500_000_000,
            deposit=200_000_000,
        )

        assert threshold.safe_threshold == 150_000_000
        assert threshold.caution_threshold == 200_000_000
        assert threshold.danger_threshold == 250_000_000
        # _format_krw(150_000_000) = "1억 5,000만원"
        assert "1억 5,000만원" in threshold.message

    def test_thresholds_when_deposit_exceeds_safe(self) -> None:
        """보증금만으로 시세의 70%를 초과할 때."""
        # 시세 5억, 보증금 4억
        # safe_max = 5억 * 0.7 - 4억 = 3.5억 - 4억 = -0.5억 → 0
        threshold = _calculate_thresholds(
            estimated_price=500_000_000,
            deposit=400_000_000,
        )

        assert threshold.safe_threshold == 0
        assert "보증금만으로도" in threshold.message

    def test_thresholds_negative_values_become_zero(self) -> None:
        """음수 임계값은 0으로 처리."""
        # 시세 3억, 보증금 3억
        # safe_max = 3억 * 0.7 - 3억 = 2.1억 - 3억 = -0.9억 → 0
        # caution_max = 3억 * 0.8 - 3억 = 2.4억 - 3억 = -0.6억 → 0
        # danger_max = 3억 * 0.9 - 3억 = 2.7억 - 3억 = -0.3억 → 0
        threshold = _calculate_thresholds(
            estimated_price=300_000_000,
            deposit=300_000_000,
        )

        assert threshold.safe_threshold == 0
        assert threshold.caution_threshold == 0
        assert threshold.danger_threshold == 0


# ---------------------------------------------------------------------------
# 통합 시나리오 테스트
# ---------------------------------------------------------------------------


class TestRiskScenarios:
    """실제 시나리오 기반 테스트."""

    def test_scenario_safe_apartment(self) -> None:
        """아파트: 보증금 3억, 시세 5억 → gap_ratio 40% → SAFE."""
        deposit = 300_000_000
        estimated_price = 500_000_000

        gap_ratio = (estimated_price - deposit) / estimated_price * 100
        risk_level = _calculate_risk_level(gap_ratio)

        assert gap_ratio == 40.0
        assert risk_level == RiskLevelEnum.SAFE

    def test_scenario_critical_underwater(self) -> None:
        """깡통전세: 보증금 4.5억, 시세 4억 → gap_ratio -12.5% → CRITICAL."""
        deposit = 450_000_000
        estimated_price = 400_000_000

        gap_ratio = (estimated_price - deposit) / estimated_price * 100
        risk_level = _calculate_risk_level(gap_ratio)

        assert gap_ratio == -12.5
        assert risk_level == RiskLevelEnum.CRITICAL

    def test_scenario_dagagu_danger(self) -> None:
        """다가구: 보증금 3.4억, 시세 4억 → gap_ratio 15% → DANGER."""
        deposit = 340_000_000
        estimated_price = 400_000_000

        gap_ratio = (estimated_price - deposit) / estimated_price * 100
        risk_level = _calculate_risk_level(gap_ratio)

        assert gap_ratio == 15.0
        assert risk_level == RiskLevelEnum.DANGER

    def test_scenario_boundary_values(self) -> None:
        """gap_ratio 경계값 테스트 (ERD 정의)."""
        # 정확히 30% → SAFE
        assert _calculate_risk_level(30.0) == RiskLevelEnum.SAFE
        # 30% 미만 → CAUTION
        assert _calculate_risk_level(29.99999) == RiskLevelEnum.CAUTION
        # 정확히 20% → CAUTION
        assert _calculate_risk_level(20.0) == RiskLevelEnum.CAUTION
        # 20% 미만 → DANGER
        assert _calculate_risk_level(19.99999) == RiskLevelEnum.DANGER
        # 0% 초과 → DANGER
        assert _calculate_risk_level(0.00001) == RiskLevelEnum.DANGER
        # 정확히 0% → CRITICAL
        assert _calculate_risk_level(0.0) == RiskLevelEnum.CRITICAL
