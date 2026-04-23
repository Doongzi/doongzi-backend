"""임대차신고제 대상 지역 판별 함수."""

from __future__ import annotations

import re

# 수도권 및 광역시·특별자치시·특별자치도 (전역 대상 — 군 지역 포함)
_METRO_PREFIXES = (
    "서울특별시",
    "경기도",
    "인천광역시",
    "부산광역시",
    "대구광역시",
    "대전광역시",
    "광주광역시",
    "울산광역시",
    "세종특별자치시",
    "제주특별자치도",
)

# 지방 도(道) 주소에서 시(市)/군(郡) 구분
# "경상남도 창원시 ..." → 대상 / "경상남도 고성군 ..." → 제외
_DO_GUN_RE = re.compile(r"^[가-힣]+도\s+[가-힣]+군\b")


def is_lease_report_target_area(address_road: str) -> bool:
    """임대차신고제 대상 지역 여부를 도로명 주소 문자열로 판별한다.

    Input:
        address_road (str): 도로명 주소 (예: "서울특별시 마포구 ...")

    Output:
        bool: 임대차신고 대상 지역이면 True

    Exception:
        없음

    Description:
        아래 조건 중 하나라도 해당하면 대상 지역으로 판정한다.
        1. 수도권(서울·경기·인천) 전역, 광역시 전역, 세종시, 제주도 — 군 포함
        2. 지방 도(道) 주소이면서 시(市) 지역 — 지방 도의 군(郡)은 제외
    """
    addr = address_road.strip()

    # 수도권·광역시 등은 군 지역이더라도 전부 대상
    for prefix in _METRO_PREFIXES:
        if addr.startswith(prefix):
            return True

    # 지방 도(道) 주소 — 군이면 제외
    if _DO_GUN_RE.match(addr):
        return False

    # 지방 도(道) 주소 중 시(市)이면 대상
    if re.match(r"^[가-힣]+도\s+[가-힣]+시\b", addr):
        return True

    return False
