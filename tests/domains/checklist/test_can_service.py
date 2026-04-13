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
    RISK_THRESHOLD_CAUTION,
    RISK_THRESHOLD_DANGER,
    RISK_THRESHOLD_SAFE,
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
    """위험 등급 판정 테스트."""

    def test_safe_at_threshold(self) -> None:
        """70% 이하는 SAFE."""
        assert _calculate_risk_level(0.70) == RiskLevelEnum.SAFE
        assert _calculate_risk_level(0.50) == RiskLevelEnum.SAFE
        assert _calculate_risk_level(0.0) == RiskLevelEnum.SAFE

    def test_caution_range(self) -> None:
        """70% 초과 ~ 80% 이하는 CAUTION."""
        assert _calculate_risk_level(0.71) == RiskLevelEnum.CAUTION
        assert _calculate_risk_level(0.75) == RiskLevelEnum.CAUTION
        assert _calculate_risk_level(0.80) == RiskLevelEnum.CAUTION

    def test_danger_range(self) -> None:
        """80% 초과 ~ 90% 이하는 DANGER."""
        assert _calculate_risk_level(0.81) == RiskLevelEnum.DANGER
        assert _calculate_risk_level(0.85) == RiskLevelEnum.DANGER
        assert _calculate_risk_level(0.90) == RiskLevelEnum.DANGER

    def test_critical_above_threshold(self) -> None:
        """90% 초과는 CRITICAL."""
        assert _calculate_risk_level(0.91) == RiskLevelEnum.CRITICAL
        assert _calculate_risk_level(1.0) == RiskLevelEnum.CRITICAL
        assert _calculate_risk_level(1.5) == RiskLevelEnum.CRITICAL

    def test_threshold_constants(self) -> None:
        """임계값 상수가 올바른지 확인."""
        assert RISK_THRESHOLD_SAFE == 0.7
        assert RISK_THRESHOLD_CAUTION == 0.8
        assert RISK_THRESHOLD_DANGER == 0.9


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
            senior_claim_amount=50_000_000,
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
            senior_claim_amount=0,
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
            senior_claim_amount=0,
        )

        assert "심각" in desc

    def test_description_danger_level(self) -> None:
        """DANGER 등급일 때 '위험' 문구 확인."""
        desc = _generate_risk_description(
            risk_level=RiskLevelEnum.DANGER,
            risk_ratio=0.85,
            deposit=400_000_000,
            estimated_price=500_000_000,
            senior_claim_amount=0,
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
        assert "150,000,000원" in threshold.message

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
        """아파트: 보증금 3억, 시세 5억 → SAFE (60%)."""
        deposit = 300_000_000
        estimated_price = 500_000_000
        senior_claim = 0

        risk_ratio = (senior_claim + deposit) / estimated_price
        risk_level = _calculate_risk_level(risk_ratio)

        assert risk_ratio == 0.6
        assert risk_level == RiskLevelEnum.SAFE

    def test_scenario_critical_underwater(self) -> None:
        """깡통전세: 보증금 4.5억, 선순위 0.5억, 시세 4억 → CRITICAL (125%)."""
        deposit = 450_000_000
        estimated_price = 400_000_000
        senior_claim = 50_000_000

        risk_ratio = (senior_claim + deposit) / estimated_price
        risk_level = _calculate_risk_level(risk_ratio)

        assert risk_ratio == 1.25
        assert risk_level == RiskLevelEnum.CRITICAL

    def test_scenario_dagagu_with_senior_claim(self) -> None:
        """다가구: 보증금 2억, 선순위 1억, 시세 4억 → CAUTION (75%)."""
        deposit = 200_000_000
        estimated_price = 400_000_000
        senior_claim = 100_000_000

        risk_ratio = (senior_claim + deposit) / estimated_price
        risk_level = _calculate_risk_level(risk_ratio)

        assert risk_ratio == 0.75
        assert risk_level == RiskLevelEnum.CAUTION

    def test_scenario_boundary_values(self) -> None:
        """경계값 테스트."""
        # 정확히 70%
        assert _calculate_risk_level(0.7) == RiskLevelEnum.SAFE
        # 70% 초과
        assert _calculate_risk_level(0.70001) == RiskLevelEnum.CAUTION
        # 정확히 80%
        assert _calculate_risk_level(0.8) == RiskLevelEnum.CAUTION
        # 80% 초과
        assert _calculate_risk_level(0.80001) == RiskLevelEnum.DANGER
        # 정확히 90%
        assert _calculate_risk_level(0.9) == RiskLevelEnum.DANGER
        # 90% 초과
        assert _calculate_risk_level(0.90001) == RiskLevelEnum.CRITICAL
