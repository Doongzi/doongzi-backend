from typing import Any

from app.domains.checklist.ledger_analysis.schema import (
    get_evidence_snippets,
    is_ready_building_ledger_payload,
)


def normalize_building_ledger_payload(payload: object) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if not is_ready_building_ledger_payload(payload):
        return None

    normalized = dict(payload)
    normalized["evidence_snippets"] = get_evidence_snippets(payload)
    return normalized
