import re
from typing import Any, Literal

RiskStatus = Literal["SAFE", "CAUTION", "DANGER", "UNKNOWN"]

DANGER_USE_KEYWORDS = (
    "근린생활시설",
    "소매점",
    "사무소",
    "업무시설",
    "판매시설",
    "숙박시설",
    "생활숙박시설",
    "공장",
    "창고",
    "위락시설",
    "종교시설",
    "교육연구시설",
    "의료시설",
)
OFFICETEL_KEYWORDS = ("오피스텔", "업무시설(오피스텔)")
CORPORATE_OWNER_KEYWORDS = (
    "주식회사",
    "회사",
    "법인",
    "신탁",
    "리츠",
    "공사",
    "공단",
    "재단",
    "조합",
    "국가",
    "지방자치",
    "시청",
    "구청",
)
CORPORATE_OWNER_MARKERS = ("(주)", "㈜")
CHANGE_HISTORY_KEYWORDS = (
    "증축",
    "대수선",
    "용도변경",
    "양성화",
    "특정건축물",
    "위반",
    "위법",
    "무단",
    "추인",
    "말소",
)
RISK_TITLES = {
    "NOT_UNIT_LEDGER": "전유부 건축물대장 확인이 필요합니다.",
    "ADDRESS_OR_UNIT_MISMATCH": "계약 대상 주소 또는 호수가 다를 수 있습니다.",
    "ACTIVE_VIOLATION": "위반건축물 여부 확인 결과입니다.",
    "NON_RESIDENTIAL_USE": "주거용도가 아닌 건물일 수 있습니다.",
    "MULTI_OWNER": "공동소유 여부 확인이 필요합니다.",
    "CORPORATE_OR_PUBLIC_OWNER": "소유자 계약 권한 확인이 필요합니다.",
    "LEGALIZATION_OR_EXTENSION_HISTORY": "건축물 변동 이력 확인이 필요합니다.",
}


def evaluate_active_violation(payload: dict[str, Any]) -> dict[str, Any]:
    violation = _get_dict(payload, "signals.violation")
    is_violation = violation.get("is_violation")

    if is_violation is True:
        return _risk_item(
            code="ACTIVE_VIOLATION",
            severity="DANGER",
            message="최신 건축물대장에 위반건축물 신호가 있습니다.",
            evidence_refs=["signals.violation"],
            confidence="HIGH",
        )
    if is_violation is False:
        return _risk_item(
            code="ACTIVE_VIOLATION",
            severity="SAFE",
            message="최신 건축물대장에서 위반건축물 신호가 확인되지 않았습니다.",
            evidence_refs=["signals.violation"],
            confidence="HIGH",
        )
    return _risk_item(
        code="ACTIVE_VIOLATION",
        severity="UNKNOWN",
        message="위반건축물 여부를 확인할 수 없습니다.",
        evidence_refs=["signals.violation"],
        confidence="LOW",
    )


def evaluate_document_type(payload: dict[str, Any]) -> dict[str, Any]:
    document = _get_dict(payload, "document")
    ledger_type = _first_text(
        document.get("detected_ledger_type"), document.get("ledger_type")
    )
    requested_detail = _first_text(
        _get_value(payload, "facts.unit.requested_detail"),
        _get_value(payload, "source.nest_address_detail"),
    )

    if not ledger_type:
        return _risk_item(
            code="NOT_UNIT_LEDGER",
            severity="UNKNOWN",
            message="건축물대장 종류를 확인할 수 없습니다.",
            evidence_refs=["document.detected_ledger_type", "document.ledger_type"],
            confidence="LOW",
        )

    has_requested_unit = _extract_ho(requested_detail) is not None
    if ledger_type != "EXCLUSIVE" and has_requested_unit:
        return _risk_item(
            code="NOT_UNIT_LEDGER",
            severity="DANGER",
            message="호실 계약인데 전유부 건축물대장이 아닙니다.",
            evidence_refs=[
                "document.detected_ledger_type",
                "source.nest_address_detail",
            ],
            confidence="HIGH",
        )
    if ledger_type != "EXCLUSIVE":
        return _risk_item(
            code="NOT_UNIT_LEDGER",
            severity="CAUTION",
            message="전유부 건축물대장이 아니므로 계약 대상과 일치하는지 추가 확인이 필요합니다.",
            evidence_refs=["document.detected_ledger_type"],
            confidence="MEDIUM",
        )
    return _risk_item(
        code="NOT_UNIT_LEDGER",
        severity="SAFE",
        message="전유부 건축물대장으로 확인됩니다.",
        evidence_refs=["document.detected_ledger_type"],
        confidence="HIGH",
    )


def evaluate_address_or_unit_mismatch(payload: dict[str, Any]) -> dict[str, Any]:
    source_road_address = _get_text(payload, "source.nest_address_road")
    ledger_road_address = _get_text(payload, "facts.identity.road_address")
    requested_detail = _first_text(
        _get_value(payload, "facts.unit.requested_detail"),
        _get_value(payload, "source.nest_address_detail"),
    )
    ledger_ho = _get_text(payload, "facts.unit.ho")
    ledger_dong = _get_text(payload, "facts.unit.dong")

    source_ho = _extract_ho(requested_detail)
    parsed_ledger_ho = _extract_ho(ledger_ho)
    source_dong = _extract_dong(requested_detail)
    parsed_ledger_dong = _extract_dong(ledger_dong)

    if _is_address_mismatch(source_road_address, ledger_road_address):
        return _risk_item(
            code="ADDRESS_OR_UNIT_MISMATCH",
            severity="DANGER",
            message="둥지 주소와 건축물대장 도로명주소가 일치하지 않습니다.",
            evidence_refs=["source.nest_address_road", "facts.identity.road_address"],
            confidence="HIGH",
        )
    if source_ho and parsed_ledger_ho and source_ho != parsed_ledger_ho:
        return _risk_item(
            code="ADDRESS_OR_UNIT_MISMATCH",
            severity="DANGER",
            message="계약 호수와 건축물대장 호수가 일치하지 않습니다.",
            evidence_refs=["source.nest_address_detail", "facts.unit.ho"],
            confidence="HIGH",
        )
    if source_dong and parsed_ledger_dong and source_dong != parsed_ledger_dong:
        return _risk_item(
            code="ADDRESS_OR_UNIT_MISMATCH",
            severity="CAUTION",
            message="계약 동 정보와 건축물대장 동 정보가 다를 수 있습니다.",
            evidence_refs=["source.nest_address_detail", "facts.unit.dong"],
            confidence="MEDIUM",
        )
    if _has_comparable_value(source_road_address, ledger_road_address) or (
        source_ho and parsed_ledger_ho
    ):
        return _risk_item(
            code="ADDRESS_OR_UNIT_MISMATCH",
            severity="SAFE",
            message="주소 또는 호수 정보가 계약 대상과 일치합니다.",
            evidence_refs=["source", "facts.identity", "facts.unit"],
            confidence="MEDIUM",
        )
    return _risk_item(
        code="ADDRESS_OR_UNIT_MISMATCH",
        severity="UNKNOWN",
        message="주소와 동호수 일치 여부를 확인할 수 없습니다.",
        evidence_refs=["source", "facts.identity", "facts.unit"],
        confidence="LOW",
    )


def evaluate_non_residential_use(payload: dict[str, Any]) -> dict[str, Any]:
    main_use = _ledger_main_use(payload)
    if not main_use:
        return _risk_item(
            code="NON_RESIDENTIAL_USE",
            severity="UNKNOWN",
            message="주용도 정보를 확인할 수 없습니다.",
            evidence_refs=["facts.title.main_use", "facts.unit.main_use"],
            confidence="LOW",
        )
    if _contains_any(main_use, OFFICETEL_KEYWORDS):
        return _risk_item(
            code="NON_RESIDENTIAL_USE",
            severity="SAFE",
            message="오피스텔 용도는 단독으로 비주거 위험 신호로 보지 않습니다.",
            evidence_refs=["facts.title.main_use", "facts.unit.main_use"],
            confidence="MEDIUM",
        )
    if _contains_any(main_use, DANGER_USE_KEYWORDS):
        return _risk_item(
            code="NON_RESIDENTIAL_USE",
            severity="DANGER",
            message="주거용이 아닌 용도로 확인되어 임대차 적합성 확인이 필요합니다.",
            evidence_refs=["facts.title.main_use", "facts.unit.main_use"],
            confidence="HIGH",
        )
    return _risk_item(
        code="NON_RESIDENTIAL_USE",
        severity="SAFE",
        message="주용도에서 명확한 비주거 위험 신호가 확인되지 않았습니다.",
        evidence_refs=["facts.title.main_use", "facts.unit.main_use"],
        confidence="MEDIUM",
    )


def evaluate_multi_owner(payload: dict[str, Any]) -> dict[str, Any]:
    owners = _get_list(payload, "facts.owners")
    if not owners:
        return _risk_item(
            code="MULTI_OWNER",
            severity="UNKNOWN",
            message="소유자 정보를 확인할 수 없습니다.",
            evidence_refs=["facts.owners"],
            confidence="LOW",
        )
    if len(owners) > 1:
        return _risk_item(
            code="MULTI_OWNER",
            severity="CAUTION",
            message="공동소유 가능성이 있어 임대 권한 확인이 필요합니다.",
            evidence_refs=["facts.owners"],
            confidence="MEDIUM",
        )
    return _risk_item(
        code="MULTI_OWNER",
        severity="SAFE",
        message="단독 소유자로 해석됩니다.",
        evidence_refs=["facts.owners"],
        confidence="MEDIUM",
    )


def evaluate_corporate_or_public_owner(payload: dict[str, Any]) -> dict[str, Any]:
    owners = _get_list(payload, "facts.owners")
    owner_text = _text_blob(owners)
    if not owner_text:
        return _risk_item(
            code="CORPORATE_OR_PUBLIC_OWNER",
            severity="UNKNOWN",
            message="소유자 성격을 확인할 수 없습니다.",
            evidence_refs=["facts.owners"],
            confidence="LOW",
        )
    if _contains_corporate_or_public_owner(owner_text):
        return _risk_item(
            code="CORPORATE_OR_PUBLIC_OWNER",
            severity="CAUTION",
            message="법인 또는 공공기관 소유 가능성이 있어 계약 권한과 위임 관계 확인이 필요합니다.",
            evidence_refs=["facts.owners"],
            confidence="MEDIUM",
        )
    return _risk_item(
        code="CORPORATE_OR_PUBLIC_OWNER",
        severity="SAFE",
        message="법인 또는 공공기관 소유 신호가 확인되지 않았습니다.",
        evidence_refs=["facts.owners"],
        confidence="MEDIUM",
    )


def evaluate_change_history(payload: dict[str, Any]) -> dict[str, Any]:
    changes = _meaningful_changes(_get_list(payload, "facts.changes"))
    change_text = _text_blob(changes)
    if not change_text:
        return _risk_item(
            code="LEGALIZATION_OR_EXTENSION_HISTORY",
            severity="UNKNOWN",
            message="변동 이력을 확인할 수 없습니다.",
            evidence_refs=["facts.changes"],
            confidence="LOW",
        )
    if _contains_any(change_text, CHANGE_HISTORY_KEYWORDS):
        return _risk_item(
            code="LEGALIZATION_OR_EXTENSION_HISTORY",
            severity="CAUTION",
            message="증축, 용도변경, 위반 또는 양성화 관련 이력이 있어 세부 확인이 필요합니다.",
            evidence_refs=["facts.changes"],
            confidence="MEDIUM",
        )
    return _risk_item(
        code="LEGALIZATION_OR_EXTENSION_HISTORY",
        severity="SAFE",
        message="주요 위험 변동 이력이 확인되지 않았습니다.",
        evidence_refs=["facts.changes"],
        confidence="MEDIUM",
    )


def evaluate_rules(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        evaluate_document_type(payload),
        evaluate_address_or_unit_mismatch(payload),
        evaluate_active_violation(payload),
        evaluate_non_residential_use(payload),
        evaluate_multi_owner(payload),
        evaluate_corporate_or_public_owner(payload),
        evaluate_change_history(payload),
    ]


def _risk_item(
    *,
    code: str,
    severity: RiskStatus,
    message: str,
    evidence_refs: list[str],
    confidence: str,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "title": RISK_TITLES[code],
        "message": message,
        "evidence_refs": evidence_refs,
        "confidence": confidence,
        "method": "rule",
    }


def _get_value(payload: dict[str, Any], path: str) -> Any:
    value: Any = payload
    for key in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _get_dict(payload: dict[str, Any], path: str) -> dict[str, Any]:
    value = _get_value(payload, path)
    return value if isinstance(value, dict) else {}


def _get_list(payload: dict[str, Any], path: str) -> list[Any]:
    value = _get_value(payload, path)
    return value if isinstance(value, list) else []


def _get_text(payload: dict[str, Any], path: str) -> str | None:
    value = _get_value(payload, path)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _ledger_main_use(payload: dict[str, Any]) -> str | None:
    return _first_text(
        _get_value(payload, "facts.title.main_use"),
        _get_value(payload, "facts.unit.main_use"),
    )


def _meaningful_changes(changes: list[Any]) -> list[Any]:
    meaningful: list[Any] = []
    for change in changes:
        if not isinstance(change, dict):
            continue
        changed_at = _first_text(change.get("changed_at"))
        content = _first_text(change.get("content"), change.get("raw"))
        if not changed_at or _is_change_header_text(content):
            continue
        meaningful.append(change)
    return meaningful


def _is_change_header_text(text: str | None) -> bool:
    if not text:
        return True
    compact = re.sub(r"[\s,.()]+", "", text)
    return any(
        header == compact or header in compact
        for header in (
            "성명명칭변동일자",
            "변동원인",
            "변동사항",
            "변동일변동내용및원인",
            "변동일변동내용민원인",
            "변동내용및원인",
            "이하여백",
        )
    )


def _first_text(*values: Any) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _text_blob(*values: Any) -> str:
    parts: list[str] = []
    for value in values:
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, dict):
            parts.append(_text_blob(*value.values()))
        elif isinstance(value, list):
            parts.append(_text_blob(*value))
    return " ".join(part for part in parts if part.strip())


def _contains_any(text: str, keywords: tuple[str, ...]) -> bool:
    compact_text = _compact_text(text)
    return any(_compact_text(keyword) in compact_text for keyword in keywords)


def _contains_corporate_or_public_owner(text: str) -> bool:
    if any(marker in text for marker in CORPORATE_OWNER_MARKERS):
        return True
    return _contains_any(text, CORPORATE_OWNER_KEYWORDS)


def _is_address_mismatch(expected: str | None, actual: str | None) -> bool:
    if not _has_comparable_value(expected, actual):
        return False
    expected_key = _extract_road_address_key(expected or "")
    actual_key = _extract_road_address_key(actual or "")
    if expected_key and actual_key:
        return expected_key != actual_key
    return _is_mismatch(expected, actual)


def _is_mismatch(expected: str | None, actual: str | None) -> bool:
    if not _has_comparable_value(expected, actual):
        return False
    expected_compact = _compact_text(expected or "")
    actual_compact = _compact_text(actual or "")
    return (
        expected_compact not in actual_compact
        and actual_compact not in expected_compact
    )


def _has_comparable_value(left: str | None, right: str | None) -> bool:
    return bool(_compact_text(left or "") and _compact_text(right or ""))


def _compact_text(text: str) -> str:
    return re.sub(r"[\s\-_,.()]+", "", text).lower()


def _extract_road_address_key(text: str) -> str | None:
    road_pattern = re.compile(
        r"([가-힣A-Za-z0-9]+?(?:로\s*\d*\s*길|로|길))\s*(\d+(?:-\d+)?)"
    )
    for prefix in reversed(list(re.finditer(r"(?:구|군|시)\s*", text))):
        match = road_pattern.match(text[prefix.end() :])
        if match:
            road_name, building_no = match.groups()
            return f"{_compact_text(road_name)}:{building_no}"

    matches = road_pattern.findall(text)
    if not matches:
        return None
    road_name, building_no = matches[-1]
    return f"{_compact_text(road_name)}:{building_no}"


def _extract_ho(text: str | None) -> str | None:
    if not text:
        return None
    match = re.search(r"(\d{1,5})\s*호", text)
    if match:
        return match.group(1).lstrip("0") or "0"
    return None


def _extract_dong(text: str | None) -> str | None:
    if not text:
        return None
    match = re.search(r"([A-Za-z가-힣0-9]{1,10})\s*동", text)
    if match:
        return _compact_text(match.group(1))
    return None
