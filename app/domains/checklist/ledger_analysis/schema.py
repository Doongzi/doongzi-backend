import re
from typing import Any, Literal

LEDGER_SCHEMA_VERSION = "building_ledger.v1"
MASKED_TEXT = "[MASKED]"

ParseStatus = Literal["PENDING", "PROCESSING", "READY", "FAILED"]


def get_parse_status(payload: object) -> ParseStatus | None:
    if not isinstance(payload, dict):
        return None
    parse_quality = payload.get("parse_quality")
    if not isinstance(parse_quality, dict):
        return None
    status = parse_quality.get("status")
    if status in ("PENDING", "PROCESSING", "READY", "FAILED"):
        return status
    return None


def get_parse_error_code(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return None
    parse_quality = payload.get("parse_quality")
    if not isinstance(parse_quality, dict):
        return None
    error_code = parse_quality.get("error_code")
    return error_code if isinstance(error_code, str) else None


def get_parse_warnings(payload: object) -> list[str]:
    if not isinstance(payload, dict):
        return []
    parse_quality = payload.get("parse_quality")
    if not isinstance(parse_quality, dict):
        return []
    warnings = parse_quality.get("warnings")
    if not isinstance(warnings, list):
        return []
    return [warning for warning in warnings if isinstance(warning, str)]


def is_ready_building_ledger_payload(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    if get_parse_status(payload) != "READY":
        return False
    return payload.get("schema_version") == LEDGER_SCHEMA_VERSION


def mask_sensitive_text(text: str) -> str:
    return re.sub(r"\b\d{6}-\d{7}\b", MASKED_TEXT, text)


def get_evidence_snippets(payload: dict[str, Any], *, limit: int = 200) -> list[str]:
    raw = payload.get("raw")
    if not isinstance(raw, dict):
        return []
    pages = raw.get("pages")
    if not isinstance(pages, list):
        return []

    snippets: list[str] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        text = page.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        snippet = mask_sensitive_text(" ".join(text.split())[:limit])
        snippets.append(snippet)
    return snippets
