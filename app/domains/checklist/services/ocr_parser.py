"""등기부등본 OCR 결과 파싱 유틸리티.

File.ocr_text (JSONB)에서 을구 섹션의 근저당, 권리침해 정보를 추출한다.
"""

from __future__ import annotations

import re
from typing import Any

# 채권최고액 추출 패턴
# 1. 숫자형: "채권최고액 금120,000,000원", "채권최고액 금 120000000 원"
AMOUNT_PATTERN_NUMERIC = re.compile(r"채권최고액\s*금?\s*([\d,\s]+)\s*원")

# 2. 한글형: "채권최고액 금1억2천만원", "채권최고액 금일억이천만원"
AMOUNT_PATTERN_KOREAN = re.compile(
    r"채권최고액\s*금?\s*([일이삼사오육칠팔구십백천만억\d]+)\s*원"
)

# 한글 숫자 변환 매핑
KOREAN_NUM_MAP = {
    "일": 1,
    "이": 2,
    "삼": 3,
    "사": 4,
    "오": 5,
    "육": 6,
    "칠": 7,
    "팔": 8,
    "구": 9,
    "십": 10,
    "백": 100,
    "천": 1000,
    "만": 10000,
    "억": 100000000,
}


def parse_korean_amount(text: str) -> int | None:
    """한글 금액 표기를 숫자로 변환한다.

    Args:
        text: 한글 금액 문자열 (예: "1억2천만", "일억이천만")

    Returns:
        금액 (원) 또는 None (파싱 실패 시)

    Note:
        한국어 금액 체계:
        - 억 (100,000,000) > 만 (10,000) > 천 (1,000) > 백 (100) > 십 (10)
        - "2천만" = 2 * 1000 * 10000 = 20,000,000
        - "1억2천만" = 1*억 + 2*천*만 = 100,000,000 + 20,000,000
    """
    if not text:
        return None

    # 공백, 쉼표 제거
    text = text.replace(" ", "").replace(",", "")

    # 순수 숫자면 바로 반환
    if text.isdigit():
        return int(text)

    try:
        # 억 단위로 분리
        억_parts = text.split("억")
        억_value = 0
        remaining = text

        if len(억_parts) == 2:
            억_prefix = 억_parts[0] or "1"
            억_value = _parse_sub_unit(억_prefix) * 100_000_000
            remaining = 억_parts[1]
        elif len(억_parts) > 2:
            return None

        # 만 단위로 분리
        만_parts = remaining.split("만")
        만_value = 0
        remaining2 = remaining

        if len(만_parts) == 2:
            만_prefix = 만_parts[0] or "1"
            만_value = _parse_sub_unit(만_prefix) * 10_000
            remaining2 = 만_parts[1]
        elif len(만_parts) > 2:
            return None

        # 나머지 (천, 백, 십, 일)
        remainder = _parse_sub_unit(remaining2) if remaining2 else 0

        total = 억_value + 만_value + remainder
        return total if total > 0 else None

    except (ValueError, IndexError):
        return None


def _parse_sub_unit(text: str) -> int:
    """천/백/십 단위 이하의 숫자를 파싱한다.

    Args:
        text: "2천", "35", "삼천오백" 등

    Returns:
        숫자 값
    """
    if not text:
        return 0

    # 순수 숫자
    if text.isdigit():
        return int(text)

    result = 0
    temp = 0

    i = 0
    while i < len(text):
        char = text[i]

        # 숫자인 경우
        if char.isdigit():
            num_str = ""
            while i < len(text) and text[i].isdigit():
                num_str += text[i]
                i += 1
            temp = int(num_str)
            continue

        # 한글 숫자인 경우
        if char in KOREAN_NUM_MAP:
            value = KOREAN_NUM_MAP[char]

            if value >= 1000:  # 천
                if temp == 0:
                    temp = 1
                result += temp * 1000
                temp = 0
            elif value >= 100:  # 백
                if temp == 0:
                    temp = 1
                result += temp * 100
                temp = 0
            elif value >= 10:  # 십
                if temp == 0:
                    temp = 1
                result += temp * 10
                temp = 0
            else:  # 일~구
                temp = value

        i += 1

    result += temp
    return result


def normalize_amount_string(text: str) -> int | None:
    """금액 문자열을 정규화하여 숫자로 변환한다.

    다양한 표기 형식을 지원:
    - 숫자형: "120,000,000", "120000000", "120 000 000"
    - 한글형: "1억2천만", "일억이천만원"
    - 혼합형: "1억 2000만"
    - 접두/접미사 포함: "금1억2천만원"

    Args:
        text: 금액 문자열

    Returns:
        금액 (원) 또는 None (파싱 실패 시)
    """
    if not text:
        return None

    # 공백, 쉼표 정리
    cleaned = text.replace(" ", "").replace(",", "")

    # "금", "원" 접두/접미사 제거 (OCR 데이터에서 자주 포함됨)
    cleaned = cleaned.lstrip("금").rstrip("원")

    # 순수 숫자면 바로 반환
    if cleaned.isdigit():
        return int(cleaned)

    # 한글 포함 시 한글 파싱
    return parse_korean_amount(cleaned)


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

        # 1. 숫자형 패턴 먼저 시도
        match = AMOUNT_PATTERN_NUMERIC.search(details)
        if match:
            amount = normalize_amount_string(match.group(1))
            if amount:
                amounts.append(amount)
                continue

        # 2. 한글형 패턴 시도
        match = AMOUNT_PATTERN_KOREAN.search(details)
        if match:
            amount = normalize_amount_string(match.group(1))
            if amount:
                amounts.append(amount)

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
