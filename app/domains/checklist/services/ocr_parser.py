"""등기부등본 OCR 결과 파싱 유틸리티.

File.ocr_text (JSONB)에서 을구 섹션의 근저당, 권리침해 정보를 추출한다.
"""

from __future__ import annotations

import re
from typing import Any

# 채권최고액 추출 패턴: "채권최고액 금120,000,000원" 또는 "채권최고액 금1억2천만원"
AMOUNT_PATTERN = re.compile(r"채권최고액\s*금?\s*([\d,]+)\s*원")

# 권리침해 키워드
RIGHTS_INFRINGEMENT_KEYWORDS = [
    "경매",
    "압류",
    "가압류",
    "가처분",
    "가등기",
    "임의경매",
    "강제경매",
]


def find_eulgu_section(ocr_data: dict[str, Any]) -> dict[str, Any] | None:
    """을구(소유권 이외의 권리에 관한 사항) 섹션을 찾는다.

    Args:
        ocr_data: File.ocr_text의 JSON 데이터

    Returns:
        을구 섹션 dict 또는 None
    """
    for section in ocr_data.get("sections", []):
        section_name = section.get("section", {}).get("name", "")
        if "을구" in section_name:
            return section
    return None


def extract_mortgage_amounts(eulgu_section: dict[str, Any]) -> list[int]:
    """활성화된 근저당 채권최고액을 추출한다.

    Args:
        eulgu_section: 을구 섹션 데이터

    Returns:
        채권최고액 목록 (원 단위)
    """
    amounts: list[int] = []

    for row in eulgu_section.get("rows", []):
        # 말소된 항목 제외
        if row.get("row_status") != "active":
            continue

        # 등기목적에서 근저당 확인
        purpose = row.get("data", {}).get("등기목적", {}).get("text_active", "")
        if "근저당" not in purpose:
            continue

        # 권리자 및 기타사항에서 채권최고액 추출
        details = (
            row.get("data", {}).get("권리자 및 기타사항", {}).get("text_active", "")
        )
        match = AMOUNT_PATTERN.search(details)
        if match:
            amount_str = match.group(1).replace(",", "")
            try:
                amounts.append(int(amount_str))
            except ValueError:
                continue

    return amounts


def detect_rights_infringement(eulgu_section: dict[str, Any]) -> list[str]:
    """활성화된 권리침해 항목을 탐지한다.

    Args:
        eulgu_section: 을구 섹션 데이터

    Returns:
        탐지된 권리침해 키워드 목록 (경매, 압류 등)
    """
    infringements: list[str] = []

    for row in eulgu_section.get("rows", []):
        # 말소된 항목 제외
        if row.get("row_status") != "active":
            continue

        # 등기목적에서 권리침해 키워드 탐지
        purpose = row.get("data", {}).get("등기목적", {}).get("text_active", "")
        for keyword in RIGHTS_INFRINGEMENT_KEYWORDS:
            if keyword in purpose and keyword not in infringements:
                infringements.append(keyword)

    return infringements


def parse_ocr_for_insurance(ocr_data: dict[str, Any] | None) -> dict[str, Any]:
    """보증보험 판정을 위한 OCR 데이터 파싱.

    Args:
        ocr_data: File.ocr_text의 JSON 데이터

    Returns:
        {
            "has_ocr_data": bool,
            "mortgage_total": int,  # 근저당 채권최고액 합계
            "has_rights_infringement": bool,
            "rights_infringement_details": list[str],
        }
    """
    if not ocr_data:
        return {
            "has_ocr_data": False,
            "mortgage_total": 0,
            "has_rights_infringement": False,
            "rights_infringement_details": [],
        }

    eulgu = find_eulgu_section(ocr_data)
    if not eulgu:
        return {
            "has_ocr_data": True,
            "mortgage_total": 0,
            "has_rights_infringement": False,
            "rights_infringement_details": [],
        }

    mortgage_amounts = extract_mortgage_amounts(eulgu)
    infringements = detect_rights_infringement(eulgu)

    return {
        "has_ocr_data": True,
        "mortgage_total": sum(mortgage_amounts),
        "has_rights_infringement": len(infringements) > 0,
        "rights_infringement_details": infringements,
    }
