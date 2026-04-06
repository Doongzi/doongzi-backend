"""보증보험 가입 요건 검증 (등기부등본 기반).

Rule-based로 HUG 전세보증보험 가입 요건을 검증한다.
등기부등본 OCR JSON을 입력받아 가입 가능 여부와 상세 사유를 반환한다.

검증 항목 (등기부등본 한정):
1. 갑구: 권리침해사항 (경매신청, 압류, 가압류, 가처분, 가등기 등) 없을 것
2. 을구: 선순위채권이 주택가격의 60% 이내일 것
3. 소유권: 건물과 토지(대지권)가 모두 임대인 소유일 것
4. 전세권: 전세계약 설정 시 말소 또는 공사 이전 필요

사용 예시:
    validator = GuaranteeInsuranceValidator(registry_data)
    result = validator.validate(
        landlord_name="최영숙",
        housing_price=300_000_000,
        deposit=283_000_000,
    )
    print(result)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ValidationStatus(str, Enum):
    """검증 결과 상태."""

    PASS = "pass"  # 통과
    FAIL = "fail"  # 실패 (가입 불가)
    WARN = "warn"  # 경고 (추가 확인 필요)


@dataclass
class ValidationItem:
    """개별 검증 항목 결과."""

    name: str  # 검증 항목명
    status: ValidationStatus
    message: str
    details: dict = field(default_factory=dict)


@dataclass
class ValidationResult:
    """전체 검증 결과."""

    can_insure: bool  # 가입 가능 여부
    items: list[ValidationItem]
    summary: str

    @property
    def failed_items(self) -> list[ValidationItem]:
        return [item for item in self.items if item.status == ValidationStatus.FAIL]

    @property
    def warning_items(self) -> list[ValidationItem]:
        return [item for item in self.items if item.status == ValidationStatus.WARN]


# ────────────────────────────────────────────────────────────────
# 권리침해 키워드 정의
# ────────────────────────────────────────────────────────────────

# 갑구에서 확인할 권리침해 키워드
RIGHTS_VIOLATION_KEYWORDS = [
    "경매",
    "강제경매",
    "임의경매",
    "압류",
    "가압류",
    "가처분",
    "가등기",
    "예고등기",
    "파산",
    "회생",
]

# 을구에서 확인할 담보권 키워드
SECURITY_RIGHT_KEYWORDS = [
    "근저당권",
    "저당권",
    "전세권",
    "질권",
]

# 말소 관련 키워드
CANCELLATION_KEYWORDS = [
    "말소",
    "해지",
    "포기",
]


class GuaranteeInsuranceValidator:
    """보증보험 가입 요건 검증기.

    등기부등본 OCR JSON을 분석하여 HUG 전세보증보험 가입 요건을 검증한다.
    """

    # 담보인정비율
    COLLATERAL_RATIO = 0.9  # 90%
    # 선순위채권 한도 비율
    SENIOR_DEBT_LIMIT_RATIO = 0.6  # 60%

    def __init__(self, registry_data: dict) -> None:
        """검증기를 초기화한다.

        Args:
            registry_data: 등기부등본 OCR JSON 데이터
        """
        self.data = registry_data
        self.sections = self._parse_sections()

    def _parse_sections(self) -> dict[str, list[dict]]:
        """섹션별 데이터를 파싱한다."""
        sections = {}
        for section_data in self.data.get("sections", []):
            section_name = section_data.get("section", {}).get("name", "")
            rows = section_data.get("rows", [])
            sections[section_name] = rows
        return sections

    def validate(
        self,
        landlord_name: str,
        housing_price: int,
        deposit: int,
        contract_date: str | None = None,
    ) -> ValidationResult:
        """보증보험 가입 요건을 검증한다.

        Args:
            landlord_name: 임대인 이름
            housing_price: 주택가격 (원)
            deposit: 전세보증금 (원)
            contract_date: 전세계약일 (YYYY-MM-DD)

        Returns:
            ValidationResult: 검증 결과
        """
        items: list[ValidationItem] = []

        # 1. 권리침해사항 검증 (갑구)
        items.append(self._check_rights_violation())

        # 2. 선순위채권 검증 (을구)
        items.append(self._check_senior_debt(housing_price))

        # 3. 소유권 검증 (갑구 + 표제부)
        items.append(self._check_ownership(landlord_name))

        # 4. 대지권 검증 (표제부)
        items.append(self._check_land_right())

        # 5. 전세권 검증 (을구)
        items.append(self._check_jeonse_right())

        # 6. 보증한도 검증
        items.append(self._check_guarantee_limit(housing_price, deposit))

        # 결과 종합
        failed = [i for i in items if i.status == ValidationStatus.FAIL]
        can_insure = len(failed) == 0

        if can_insure:
            summary = "보증보험 가입 요건을 충족합니다."
        else:
            reasons = [f"- {i.name}: {i.message}" for i in failed]
            summary = "보증보험 가입이 불가합니다.\n" + "\n".join(reasons)

        return ValidationResult(
            can_insure=can_insure,
            items=items,
            summary=summary,
        )

    def _check_rights_violation(self) -> ValidationItem:
        """갑구에서 권리침해사항을 검증한다.

        검증 항목:
        - 경매신청, 압류, 가압류, 가처분, 가등기 등이 없을 것
        """
        violations = []

        # 갑구 섹션 찾기
        gap_gu_rows = self._get_section_rows("갑구")

        for row in gap_gu_rows:
            if row.get("row_status") == "canceled":
                continue  # 말소된 항목 제외

            data = row.get("data", {})
            purpose = self._get_active_text(data.get("등기목적", {}))
            details = self._get_active_text(data.get("권리자 및 기타사항", {}))
            receipt = self._get_active_text(data.get("접수", {}))

            # 권리침해 키워드 확인
            for keyword in RIGHTS_VIOLATION_KEYWORDS:
                if keyword in purpose:
                    violations.append({
                        "type": keyword,
                        "purpose": purpose,
                        "receipt": receipt,
                        "details": details[:100],  # 상세 내용 일부
                    })
                    break

        if violations:
            return ValidationItem(
                name="권리침해사항",
                status=ValidationStatus.FAIL,
                message=f"권리침해사항 {len(violations)}건 발견: {', '.join(v['type'] for v in violations)}",
                details={"violations": violations},
            )

        return ValidationItem(
            name="권리침해사항",
            status=ValidationStatus.PASS,
            message="권리침해사항 없음",
        )

    def _check_senior_debt(self, housing_price: int) -> ValidationItem:
        """을구에서 선순위채권을 검증한다.

        검증 항목:
        - 선순위채권이 주택가격의 60% 이내일 것
        """
        total_debt = 0
        debts = []

        # 을구 섹션 찾기
        eul_gu_rows = self._get_section_rows("을구")

        for row in eul_gu_rows:
            if row.get("row_status") == "canceled":
                continue  # 말소된 항목 제외

            data = row.get("data", {})
            purpose = self._get_active_text(data.get("등기목적", {}))
            details = self._get_active_text(data.get("권리자 및 기타사항", {}))

            # 근저당권 확인
            if "근저당권" in purpose and "말소" not in purpose:
                amount = self._extract_amount(details, "채권최고액")
                if amount > 0:
                    total_debt += amount
                    debts.append({
                        "type": "근저당권",
                        "amount": amount,
                        "details": details[:100],
                    })

            # 저당권 확인
            elif "저당권" in purpose and "말소" not in purpose:
                amount = self._extract_amount(details, "채권액")
                if amount > 0:
                    total_debt += amount
                    debts.append({
                        "type": "저당권",
                        "amount": amount,
                        "details": details[:100],
                    })

        # 한도 계산
        limit = int(housing_price * self.SENIOR_DEBT_LIMIT_RATIO)
        ratio = (total_debt / housing_price * 100) if housing_price > 0 else 0

        if total_debt > limit:
            return ValidationItem(
                name="선순위채권",
                status=ValidationStatus.FAIL,
                message=f"선순위채권 {total_debt:,}원이 한도 {limit:,}원(주택가격의 60%)을 초과",
                details={
                    "total_debt": total_debt,
                    "limit": limit,
                    "ratio": f"{ratio:.1f}%",
                    "debts": debts,
                },
            )

        return ValidationItem(
            name="선순위채권",
            status=ValidationStatus.PASS,
            message=f"선순위채권 {total_debt:,}원 (주택가격의 {ratio:.1f}%, 한도 60% 이내)",
            details={
                "total_debt": total_debt,
                "limit": limit,
                "ratio": f"{ratio:.1f}%",
                "debts": debts,
            },
        )

    def _check_ownership(self, landlord_name: str) -> ValidationItem:
        """소유권을 검증한다.

        검증 항목:
        - 건물이 임대인 소유일 것
        """
        # 갑구에서 현재 소유자 확인
        gap_gu_rows = self._get_section_rows("갑구")

        current_owner = None
        for row in reversed(gap_gu_rows):  # 최신 소유권이전부터 확인
            if row.get("row_status") == "canceled":
                continue

            data = row.get("data", {})
            purpose = self._get_active_text(data.get("등기목적", {}))
            details = self._get_active_text(data.get("권리자 및 기타사항", {}))

            if "소유권" in purpose:
                # 소유자 이름 추출
                owner_match = re.search(r"소유자\s+(\S+)", details)
                if owner_match:
                    current_owner = owner_match.group(1)
                    break

        if current_owner is None:
            return ValidationItem(
                name="소유권",
                status=ValidationStatus.WARN,
                message="소유자 정보를 확인할 수 없음",
            )

        # 임대인과 소유자 일치 여부 확인
        # 이름 정규화 (공백 제거, 부분 매칭 허용)
        normalized_owner = current_owner.replace(" ", "")
        normalized_landlord = landlord_name.replace(" ", "")

        if normalized_landlord in normalized_owner or normalized_owner in normalized_landlord:
            return ValidationItem(
                name="소유권",
                status=ValidationStatus.PASS,
                message=f"소유자({current_owner})와 임대인({landlord_name}) 일치",
                details={"owner": current_owner},
            )

        return ValidationItem(
            name="소유권",
            status=ValidationStatus.FAIL,
            message=f"소유자({current_owner})와 임대인({landlord_name}) 불일치",
            details={"owner": current_owner, "landlord": landlord_name},
        )

    def _check_land_right(self) -> ValidationItem:
        """대지권을 검증한다.

        검증 항목:
        - 토지(대지권)도 소유일 것
        """
        # 표제부(대지권의 표시) 확인
        land_right_rows = self._get_section_rows("표제부(대지권의 표시)")

        has_land_right = False
        land_right_type = None

        for row in land_right_rows:
            if row.get("row_status") == "canceled":
                continue

            data = row.get("data", {})
            right_type = self._get_active_text(data.get("대지권종류", {}))

            if "소유권대지권" in right_type:
                has_land_right = True
                land_right_type = "소유권대지권"
                break

        if has_land_right:
            return ValidationItem(
                name="대지권",
                status=ValidationStatus.PASS,
                message=f"대지권 확인됨 ({land_right_type})",
                details={"type": land_right_type},
            )

        # 대지권이 없으면 토지 별도 확인 필요
        return ValidationItem(
            name="대지권",
            status=ValidationStatus.WARN,
            message="대지권 정보 없음 - 토지 소유권 별도 확인 필요",
        )

    def _check_jeonse_right(self) -> ValidationItem:
        """전세권을 검증한다.

        검증 항목:
        - 전세계약 설정 시 말소 또는 공사 이전 필요
        """
        # 을구에서 전세권 확인
        eul_gu_rows = self._get_section_rows("을구")

        active_jeonse_rights = []

        for row in eul_gu_rows:
            if row.get("row_status") == "canceled":
                continue

            data = row.get("data", {})
            purpose = self._get_active_text(data.get("등기목적", {}))
            details = self._get_active_text(data.get("권리자 및 기타사항", {}))

            if "전세권" in purpose and "말소" not in purpose:
                amount = self._extract_amount(details, "전세금")
                active_jeonse_rights.append({
                    "purpose": purpose,
                    "amount": amount,
                    "details": details[:100],
                })

        if active_jeonse_rights:
            return ValidationItem(
                name="전세권",
                status=ValidationStatus.WARN,
                message=f"전세권 {len(active_jeonse_rights)}건 설정됨 - 말소 또는 공사 이전 필요",
                details={"jeonse_rights": active_jeonse_rights},
            )

        return ValidationItem(
            name="전세권",
            status=ValidationStatus.PASS,
            message="설정된 전세권 없음",
        )

    def _check_guarantee_limit(
        self,
        housing_price: int,
        deposit: int,
    ) -> ValidationItem:
        """보증한도를 검증한다.

        보증한도 = 주택가격 × 담보인정비율(90%) - 선순위채권
        """
        # 선순위채권 계산
        total_debt = self._calculate_total_senior_debt()

        # 보증한도 계산
        guarantee_limit = int(housing_price * self.COLLATERAL_RATIO) - total_debt
        guarantee_limit = max(0, guarantee_limit)

        if deposit <= guarantee_limit:
            return ValidationItem(
                name="보증한도",
                status=ValidationStatus.PASS,
                message=f"보증금 {deposit:,}원 ≤ 보증한도 {guarantee_limit:,}원",
                details={
                    "deposit": deposit,
                    "guarantee_limit": guarantee_limit,
                    "housing_price": housing_price,
                    "collateral_ratio": f"{self.COLLATERAL_RATIO * 100:.0f}%",
                    "senior_debt": total_debt,
                },
            )

        return ValidationItem(
            name="보증한도",
            status=ValidationStatus.FAIL,
            message=f"보증금 {deposit:,}원 > 보증한도 {guarantee_limit:,}원",
            details={
                "deposit": deposit,
                "guarantee_limit": guarantee_limit,
                "exceeded_amount": deposit - guarantee_limit,
            },
        )

    # ────────────────────────────────────────────────────────────────
    # 헬퍼 메서드
    # ────────────────────────────────────────────────────────────────

    def _get_section_rows(self, section_keyword: str) -> list[dict]:
        """섹션명에 해당하는 rows를 반환한다."""
        for section_name, rows in self.sections.items():
            if section_keyword in section_name:
                return rows
        return []

    @staticmethod
    def _get_active_text(field: dict) -> str:
        """활성(말소되지 않은) 텍스트를 반환한다."""
        return field.get("text_active", "") or field.get("text_all", "")

    @staticmethod
    def _extract_amount(text: str, keyword: str = "") -> int:
        """텍스트에서 금액을 추출한다.

        예: "채권최고액 금4,800,000,000원" → 4800000000
        """
        # 키워드 뒤의 금액 패턴 찾기
        if keyword:
            pattern = rf"{keyword}\s*금?([\d,]+)\s*원"
        else:
            pattern = r"금?([\d,]+)\s*원"

        match = re.search(pattern, text)
        if match:
            amount_str = match.group(1).replace(",", "")
            try:
                return int(amount_str)
            except ValueError:
                pass
        return 0

    def _calculate_total_senior_debt(self) -> int:
        """선순위채권 총액을 계산한다."""
        total = 0
        eul_gu_rows = self._get_section_rows("을구")

        for row in eul_gu_rows:
            if row.get("row_status") == "canceled":
                continue

            data = row.get("data", {})
            purpose = self._get_active_text(data.get("등기목적", {}))
            details = self._get_active_text(data.get("권리자 및 기타사항", {}))

            if "근저당권" in purpose and "말소" not in purpose:
                total += self._extract_amount(details, "채권최고액")
            elif "저당권" in purpose and "말소" not in purpose:
                total += self._extract_amount(details, "채권액")

        return total


# ────────────────────────────────────────────────────────────────
# 실행 예시
# ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import json
    from pathlib import Path

    # 예시 JSON 로드
    json_path = Path(__file__).parent.parent / "2.서울특별시_중구_황학동_1572_동광팰리스_제3층_제304호.json"

    if json_path.exists():
        with open(json_path, encoding="utf-8") as f:
            registry_data = json.load(f)

        # 검증 실행
        validator = GuaranteeInsuranceValidator(registry_data)
        result = validator.validate(
            landlord_name="최영숙",
            housing_price=300_000_000,  # 주택가격 3억원 가정
            deposit=283_000_000,  # 보증금 2.83억원
        )

        # 결과 출력
        print("=" * 60)
        print("보증보험 가입 요건 검증 결과")
        print("=" * 60)
        print(f"\n가입 가능 여부: {'✓ 가능' if result.can_insure else '✗ 불가'}")
        print(f"\n{result.summary}")
        print("\n" + "-" * 60)
        print("상세 검증 결과:")
        print("-" * 60)

        for item in result.items:
            status_icon = {
                ValidationStatus.PASS: "✓",
                ValidationStatus.FAIL: "✗",
                ValidationStatus.WARN: "⚠",
            }[item.status]
            print(f"\n[{status_icon}] {item.name}")
            print(f"    {item.message}")
            if item.details:
                for key, value in item.details.items():
                    if isinstance(value, list):
                        print(f"    - {key}:")
                        for v in value[:3]:  # 최대 3개만 출력
                            print(f"      • {v}")
                    elif isinstance(value, (int, float)) and key not in ("ratio",):
                        print(f"    - {key}: {value:,}")
                    else:
                        print(f"    - {key}: {value}")
    else:
        print(f"파일을 찾을 수 없습니다: {json_path}")
