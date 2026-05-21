from typing import Any, Literal

RiskStatus = Literal["SAFE", "CAUTION", "DANGER", "UNKNOWN"]


def evaluate_active_violation(payload: dict[str, Any]) -> dict[str, Any]:
    signals = payload.get("signals")
    violation = signals.get("violation", {}) if isinstance(signals, dict) else {}
    if not isinstance(violation, dict):
        violation = {}
    is_violation = violation.get("is_violation")

    if is_violation is True:
        return {
            "key": "ACTIVE_VIOLATION",
            "status": "DANGER",
            "message": "최신 건축물대장에 위반건축물 신호가 있습니다.",
            "evidence_refs": ["signals.violation"],
            "confidence": "HIGH",
        }
    if is_violation is False:
        return {
            "key": "ACTIVE_VIOLATION",
            "status": "SAFE",
            "message": "최신 건축물대장에서 위반건축물 신호가 확인되지 않았습니다.",
            "evidence_refs": ["signals.violation"],
            "confidence": "HIGH",
        }
    return {
        "key": "ACTIVE_VIOLATION",
        "status": "UNKNOWN",
        "message": "위반건축물 여부를 확인할 수 없습니다.",
        "evidence_refs": ["signals.violation"],
        "confidence": "LOW",
    }


def evaluate_rules(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [evaluate_active_violation(payload)]
