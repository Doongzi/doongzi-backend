import uuid
import logging
import json
from typing import Any

import openai
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.alerting import send_discord_alert
from app.core.config import get_settings
from app.domains.checklist.exceptions import (
    LedgerAnalysisNotReadyException,
    LLMAPIException,
    LLMRateLimitException,
    LLMResponseParseException,
)
from app.domains.checklist.factory.item_keys import BUILDING_ANALYZE
from app.domains.checklist.llm.client import get_llm_client
from app.domains.checklist.llm.rate_limit import (
    consume_llm_limit,
    rollback_llm_limit,
)
from app.domains.checklist.ledger_analysis.schema import (
    get_parse_error_code,
    get_parse_status,
    get_parse_warnings,
    is_ready_building_ledger_payload,
    mask_sensitive_text,
)
from app.domains.checklist.ledger_analysis.normalizer import (
    normalize_building_ledger_payload,
)
from app.domains.checklist.ledger_analysis.rules import evaluate_rules
from app.domains.checklist.schemas import LLMReportData, LedgerAnalysisReadinessData
from app.domains.checklist.services.checklist_service import toggle_checklist_item
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.checklist import ChecklistStatus
from app.models.analysis import File, LLMReport
from app.models.enums import ChecklistStatusEnum, DocumentTypeEnum, FileRoleEnum
from app.models.nest import Nest

logger = logging.getLogger("checklist.ledger_analysis.service")

_LEDGER_LLM_SCHEMA = """
아래 JSON 구조로만 반환하세요. 마크다운 코드블록이나 설명 텍스트는 넣지 마세요.
입력에 없는 사실은 새로 만들지 말고 null 또는 빈 배열로 반환하세요.
모든 key는 생략하지 말고 반드시 포함하세요.

{
  "headline": null,
  "summary": null,
  "change_history_comment": null,
  "change_history_items": [
    {
      "date": null,
      "title": null,
      "summary": null,
      "checkpoint": null,
      "tone": "SAFE"
    }
  ],
  "contract_checkpoints": [],
  "caution": null
}
"""

_LEDGER_LLM_INPUT_DESCRIPTION = """
입력 JSON은 backend가 건축물대장 PDF에서 구조화한 facts와 rule 기반 신호입니다.
LLM은 이 값을 다시 파싱하거나 위험도를 재판정하지 않고, 사용자에게 보여줄 설명만 작성합니다.

입력 구조:
- summary: backend가 확정한 전체 판정입니다.
  - status: SAFE, CAUTION, DANGER, UNKNOWN 중 하나입니다.
  - title/message: 화면 기본 요약 문구입니다.
  - primary_findings: DANGER 또는 CAUTION 신호 제목 목록입니다.
- document_info: 문서 유형과 대장 유형입니다.
  - ledger_type/detected_ledger_type: EXCLUSIVE이면 전유부, TITLE이면 표제부 계열입니다.
- facts.identity: 대장 주소와 호명칭 등 계약 대상 식별 정보입니다.
- facts.title: 건물 전체 표제 정보입니다.
- facts.unit: 전유부 호실 정보입니다. 층, 호수, 주용도, 구조, 전유면적이 들어갈 수 있습니다.
- facts.owners: 소유자명, 지분, 변동일자, 변동원인입니다.
- facts.changes: 변동 이력입니다. 신축, 소유권 이전, 표시 정정, 증축, 용도변경, 위반, 양성화 표현이 있는지 설명할 때 사용합니다.
- attention_risks: SAFE가 아닌 rule 신호 목록입니다. 이 목록의 severity는 확정값입니다.
- parse_warnings: 추출 과정의 경고 코드입니다. 사용자에게 코드명 그대로 노출하지 않습니다.
"""

_LEDGER_LLM_GENERATION_RULES = """
[생성 순서]
1. summary.status와 attention_risks를 먼저 확인해 전체 톤을 정하세요.
2. facts.unit/title에서 대장 종류, 호수, 주용도, 층, 구조, 면적을 확인하세요.
3. facts.owners에서 계약 상대와 대조할 소유자 정보를 확인하세요.
4. facts.changes에서 현재 계약에 의미 있는 변동 이력이 있는지 확인하세요.
5. 위 정보를 바탕으로 ai_commentary JSON만 작성하세요.

[판단 경계]
- status와 attention_risks[].severity는 backend rule 결과이므로 변경하거나 반박하지 마세요.
- 새로운 위험 항목을 만들어내지 마세요.
- 입력에 없는 날짜, 면적, 소유자, 위반 여부, 용도는 추정하지 마세요.
- 오피스텔 표기만으로 주거 가능 여부, 관리사무소 확인, 사용승인서/허가서 확인 같은 주의 문구를 만들지 마세요.
- 오피스텔은 attention_risks에 명시적인 비주거/불일치 신호가 있을 때만 계약상 확인 필요로 설명하세요.
- parse_warnings는 "일부 항목은 원문 확인이 필요합니다"처럼 풀어 쓰고, 코드명은 쓰지 마세요.
- 개발자용 용어(rule, parser, pdfplumber, schema, source, evidence_refs, JSON key)는 출력하지 마세요.
- 법률 자문처럼 단정하지 말고, 계약 전 확인 포인트로 표현하세요.

[문체]
- 한국어 존댓말을 사용하세요.
- 사회초년생 임차인이 이해할 수 있게 짧고 쉬운 문장으로 쓰세요.
- 위협적으로 과장하지 말고, 확인할 행동을 구체적으로 안내하세요.
- "가능성이 있습니다"만 반복하지 말고, 어느 항목을 어떤 서류/상대와 대조해야 하는지 쓰세요.

[필드별 작성 기준]
- headline: 아래 상태별 문구 중 하나만 그대로 씁니다.
  - SAFE: "계약상 큰 위험 신호는 없습니다"
  - CAUTION: "확인이 필요한 항목이 있습니다"
  - DANGER: "위험 신호가 발견되었습니다"
  - UNKNOWN: "원문 확인이 필요합니다"
- summary: 1~2문장. 계약 대상 일치, 주거용도, 소유자 확인, 위반/변동 이력처럼 계약 안전에 직접 영향을 주는 내용만 설명합니다.
- summary 첫 문장은 headline과 같은 결론을 다른 말로 반복하지 말고, 왜 그렇게 판단했는지 바로 설명합니다.
- summary에는 대장 종류, 층, 면적, 구조 같은 단순 사실을 나열하지 마세요. 단, 불일치나 확인 필요 사유일 때만 언급하세요.
- change_history_comment: 변동 이력이 있으면 1~2문장으로 의미를 설명합니다. 변동 이력이 없으면 null입니다.
- change_history_items: facts.changes와 같은 순서로 각 변동 이력을 사람이 읽기 쉽게 정리합니다. 변동 이력이 없으면 []입니다.
  - date: 입력 changed_at을 그대로 쓰고, 없으면 null입니다.
  - title: "신축 이력", "소유권 이전", "표시 변경", "증축 이력", "위반 관련 이력", "기타 변동"처럼 짧게 분류합니다.
  - summary: 원문을 그대로 반복하지 말고 어떤 변경인지 1문장으로 풀어 씁니다.
  - checkpoint: 계약 전에 확인할 점이 있으면 1문장, 없으면 null입니다.
  - tone: "SAFE", "CAUTION", "DANGER" 중 하나입니다.
  - 신축으로 신규 작성, 대장 최초 작성, 소유권 이전, 단순 표시 정정처럼 계약 리스크로 보기 어려운 이력은 SAFE입니다.
  - 증축, 용도변경, 면적 변경, 구조 변경, 호수 변경처럼 계약 대상 재확인이 필요한 이력은 CAUTION입니다.
  - 위반건축물, 무단, 불법, 시정명령, 철거명령처럼 직접 위험 신호가 있는 이력은 DANGER입니다.
  - SAFE 이력의 checkpoint는 원칙적으로 null입니다. 확인할 행동을 만들지 마세요.
- contract_checkpoints: 계약 전 별도로 확인할 행동이 명확할 때만 0~2개 작성합니다. 각 항목은 28자 이내의 짧은 문구로 씁니다.
- contract_checkpoints는 summary와 중복되거나 아래 상세 섹션에서 자연스럽게 확인되는 내용이면 []로 둡니다.
- caution: 참고용 고지 1문장. 불확실하거나 추가 확인이 필요한 경우에만 작성하고, 아니면 null입니다.

[출력 규칙]
- 반드시 순수 JSON만 반환하세요.
- key를 생략하지 마세요.
- 문자열이 필요 없으면 null, 목록이 없으면 []를 반환하세요.
- contract_checkpoints에는 빈 문자열, 중복 문구, 불필요한 확인 행동을 넣지 마세요.
- change_history_items는 facts.changes보다 많은 항목을 만들지 마세요.
"""


async def _ensure_nest_owner(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    nest = await db.get(Nest, nest_id)
    if nest is None:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()


async def get_latest_primary_ledger_file(
    db: AsyncSession,
    nest_id: uuid.UUID,
) -> File | None:
    result = await db.execute(
        select(File)
        .where(
            File.nest_id == nest_id,
            File.document_type == DocumentTypeEnum.LEDGER,
            File.file_role == FileRoleEnum.PRIMARY,
            File.s3_url.is_not(None),
        )
        .order_by(File.created_at.desc(), File.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _get_latest_ledger_report(
    db: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
) -> LLMReport | None:
    result = await db.execute(
        select(LLMReport)
        .where(
            LLMReport.nest_id == nest_id,
            LLMReport.file_id == file_id,
        )
        .order_by(LLMReport.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _to_llm_report_data(report: LLMReport) -> LLMReportData:
    return LLMReportData(
        id=report.id,
        nest_id=report.nest_id,
        file_id=report.file_id,
        output_report=report.output_report,
        summary=report.summary,
        ai_model=report.ai_model,
        created_at=report.created_at,
    )


def _overall_status(items: list[dict[str, Any]]) -> str:
    statuses = {item.get("severity") for item in items}
    if "DANGER" in statuses:
        return "DANGER"
    if "CAUTION" in statuses:
        return "CAUTION"
    if "UNKNOWN" in statuses:
        return "UNKNOWN"
    return "SAFE"


def _summary_text(status: str) -> tuple[str, str]:
    if status == "DANGER":
        return (
            "위험 신호가 발견되었습니다.",
            "계약 전 반드시 건축물대장 원문과 임대 권한을 추가 확인해야 합니다.",
        )
    if status == "CAUTION":
        return (
            "확인이 필요한 항목이 있습니다.",
            "계약 대상, 용도, 소유자 또는 변동 이력에서 추가 확인 항목이 발견되었습니다.",
        )
    if status == "UNKNOWN":
        return (
            "확인하지 못한 항목이 있습니다.",
            "PDF에서 일부 정보를 안정적으로 추출하지 못해 원문 확인이 필요합니다.",
        )
    return (
        "뚜렷한 위험 신호가 발견되지 않았습니다.",
        "건축물대장 기준의 주요 자동 점검 항목에서 위험 신호가 확인되지 않았습니다.",
    )


def _primary_findings(risks: list[dict[str, Any]]) -> list[str]:
    return [
        risk["title"] for risk in risks if risk.get("severity") in ("DANGER", "CAUTION")
    ][:5]


def _sanitize_for_report(value: Any) -> Any:
    if isinstance(value, str):
        return mask_sensitive_text(value)
    if isinstance(value, list):
        return [_sanitize_for_report(item) for item in value]
    if isinstance(value, dict):
        return {key: _sanitize_for_report(item) for key, item in value.items()}
    return value


def _unique_evidence_refs(risks: list[dict[str, Any]]) -> list[str]:
    refs: list[str] = []
    for risk in risks:
        for ref in risk.get("evidence_refs", []):
            if isinstance(ref, str) and ref not in refs:
                refs.append(ref)
    return refs


def _build_evidence(
    file: File,
    risks: list[dict[str, Any]],
    snippets: list[Any],
) -> dict[str, Any]:
    evidence_refs = _unique_evidence_refs(risks)
    evidence_snippets = [
        {
            "ref": "raw.pages[].text",
            "label": "건축물대장 원문 일부",
            "text": snippet,
        }
        for snippet in snippets
        if isinstance(snippet, str) and snippet.strip()
    ]
    return {
        "source_file_id": str(file.id),
        "evidence_refs": evidence_refs,
        "evidence_snippets": evidence_snippets,
    }


def _build_ledger_report_base(
    file: File,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    risks = evaluate_rules(payload)
    status = _overall_status(risks)
    title, message = _summary_text(status)
    summary = {
        "status": status,
        "title": title,
        "message": message,
        "primary_findings": _primary_findings(risks),
    }
    document = (
        payload.get("document") if isinstance(payload.get("document"), dict) else {}
    )
    output_report = {
        "document_info": {
            "document_type": "건축물대장",
            "ledger_type": file.ledger_type.value if file.ledger_type else None,
            "detected_ledger_type": document.get("detected_ledger_type"),
        },
        "summary": summary,
        "facts": _sanitize_for_report(payload.get("facts", {})),
        "risks": risks,
        "evidence": _build_evidence(
            file,
            risks,
            payload.get("evidence_snippets", []),
        ),
    }
    return output_report, summary


def _compact_dict(data: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    return {
        key: data.get(key) for key in keys if data.get(key) not in (None, "", [], {})
    }


def _meaningful_ledger_changes(facts: dict[str, Any]) -> list[dict[str, Any]]:
    changes = facts.get("changes")
    if not isinstance(changes, list):
        return []

    result: list[dict[str, Any]] = []
    for change in changes:
        if not isinstance(change, dict):
            continue
        content = change.get("content") or change.get("raw")
        changed_at = change.get("changed_at")
        if not changed_at or not content:
            continue
        result.append(
            _compact_dict(
                change,
                ["changed_at", "change_reason", "content", "raw", "keywords"],
            )
        )
    return result[:10]


def _build_ledger_llm_input(
    output_report: dict[str, Any],
    parse_warnings: list[str],
) -> dict[str, Any]:
    facts = output_report.get("facts")
    facts = facts if isinstance(facts, dict) else {}
    identity = facts.get("identity") if isinstance(facts.get("identity"), dict) else {}
    title = facts.get("title") if isinstance(facts.get("title"), dict) else {}
    unit = facts.get("unit") if isinstance(facts.get("unit"), dict) else {}
    owners = facts.get("owners") if isinstance(facts.get("owners"), list) else []
    risks = (
        output_report.get("risks")
        if isinstance(output_report.get("risks"), list)
        else []
    )

    return {
        "summary": output_report.get("summary"),
        "document_info": _compact_dict(
            output_report.get("document_info", {}),
            ["document_type", "ledger_type", "detected_ledger_type"],
        )
        if isinstance(output_report.get("document_info"), dict)
        else {},
        "facts": {
            "identity": _compact_dict(
                identity,
                ["road_address", "address_road", "unit_name"],
            ),
            "title": _compact_dict(title, ["main_use", "structure", "total_floor"]),
            "unit": _compact_dict(
                unit,
                [
                    "requested_detail",
                    "ho",
                    "floor",
                    "main_use",
                    "structure",
                    "exclusive_area_m2",
                ],
            ),
            "owners": [
                _compact_dict(
                    owner,
                    ["name", "share", "changed_at", "change_reason"],
                )
                for owner in owners
                if isinstance(owner, dict)
            ][:5],
            "changes": _meaningful_ledger_changes(facts),
        },
        "attention_risks": [
            _compact_dict(
                risk,
                ["code", "severity", "title", "message", "confidence"],
            )
            for risk in risks
            if isinstance(risk, dict) and risk.get("severity") != "SAFE"
        ],
        "parse_warnings": parse_warnings[:10],
    }


def _build_ledger_llm_messages(llm_input: dict[str, Any]) -> list[dict[str, str]]:
    developer_prompt = f"""당신은 건축물대장 분석 결과를 임차인이 이해하기 쉽게 요약하는 보조 설명기입니다.
법률 자문을 제공하지 않으며, 분석 결과는 참고용입니다.

=== 입력 JSON 구조 ===
{_LEDGER_LLM_INPUT_DESCRIPTION}

=== 출력 형식 ===
{_LEDGER_LLM_SCHEMA}

=== 작성 기준 ===
{_LEDGER_LLM_GENERATION_RULES}"""

    user_prompt = f"""다음 건축물대장 분석 결과를 바탕으로 ai_commentary JSON을 작성하세요.

{json.dumps(llm_input, ensure_ascii=False, indent=2)}"""

    return [
        {"role": "developer", "content": developer_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _normalize_ledger_llm_commentary(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise LLMResponseParseException()

    checkpoints = value.get("contract_checkpoints")
    if not isinstance(checkpoints, list):
        checkpoints = []
    clean_checkpoints: list[str] = []
    for item in checkpoints:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if text and text not in clean_checkpoints:
            clean_checkpoints.append(text)

    def clean_text(key: str) -> str | None:
        item = value.get(key)
        if not isinstance(item, str):
            return None
        text = item.strip()
        return text or None

    def clean_item_text(item: dict[str, Any], key: str) -> str | None:
        raw = item.get(key)
        if not isinstance(raw, str):
            return None
        text = raw.strip()
        return text or None

    raw_change_items = value.get("change_history_items")
    clean_change_items: list[dict[str, Any]] = []
    if isinstance(raw_change_items, list):
        for item in raw_change_items:
            if not isinstance(item, dict):
                continue
            tone = clean_item_text(item, "tone") or "SAFE"
            if tone == "INFO":
                tone = "SAFE"
            if tone not in ("SAFE", "CAUTION", "DANGER"):
                tone = "SAFE"
            normalized = {
                "date": clean_item_text(item, "date"),
                "title": clean_item_text(item, "title"),
                "summary": clean_item_text(item, "summary"),
                "checkpoint": clean_item_text(item, "checkpoint"),
                "tone": tone,
            }
            if normalized["title"] or normalized["summary"]:
                clean_change_items.append(normalized)

    return {
        "headline": clean_text("headline"),
        "summary": clean_text("summary"),
        "change_history_comment": clean_text("change_history_comment"),
        "change_history_items": clean_change_items[:10],
        "contract_checkpoints": clean_checkpoints[:2],
        "caution": clean_text("caution"),
    }


def _canonical_ledger_headline(status: str | None) -> str | None:
    if status == "SAFE":
        return "계약상 큰 위험 신호는 없습니다"
    if status == "CAUTION":
        return "확인이 필요한 항목이 있습니다"
    if status == "DANGER":
        return "위험 신호가 발견되었습니다"
    if status == "UNKNOWN":
        return "원문 확인이 필요합니다"
    return None


def _ledger_summary_status(output_report: dict[str, Any]) -> str | None:
    summary = output_report.get("summary")
    if not isinstance(summary, dict):
        return None
    status = summary.get("status")
    return status if isinstance(status, str) else None


async def _build_ledger_llm_commentary(
    redis: Redis,
    *,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    output_report: dict[str, Any],
    parse_warnings: list[str],
) -> tuple[dict[str, Any], str]:
    rate_key, cooldown_key = await consume_llm_limit(
        redis,
        user_id=user_id,
        nest_id=nest_id,
        document_key="ledger",
    )

    settings = get_settings()
    client = get_llm_client()
    messages = _build_ledger_llm_messages(
        _build_ledger_llm_input(output_report, parse_warnings)
    )

    try:
        response = await client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=messages,
            response_format={"type": "json_object"},
        )
    except openai.RateLimitError as e:
        logger.warning("Ledger LLM rate limit exceeded: %s", e)
        send_discord_alert(
            title="OpenAI API quota 초과",
            description=f"건축물대장 LLM 보조 분석 중 `RateLimitError`가 발생했습니다.\n\n**에러 내용:** {e}",
            level="critical",
        )
        await rollback_llm_limit(
            redis,
            rate_key=rate_key,
            cooldown_key=cooldown_key,
        )
        raise LLMRateLimitException()
    except openai.APIError as e:
        logger.error("Ledger LLM API error: %s", e)
        await rollback_llm_limit(
            redis,
            rate_key=rate_key,
            cooldown_key=cooldown_key,
        )
        raise LLMAPIException()

    try:
        commentary = json.loads(response.choices[0].message.content or "{}")
    except json.JSONDecodeError as e:
        logger.error("Ledger LLM response parse error: %s", e)
        raise LLMResponseParseException()

    normalized = _normalize_ledger_llm_commentary(commentary)
    normalized["headline"] = _canonical_ledger_headline(
        _ledger_summary_status(output_report)
    )
    return normalized, response.model


def _with_rule_signals(
    payload: object,
    risks: list[dict[str, Any]],
    status: str,
) -> object:
    if not isinstance(payload, dict):
        return payload

    updated = dict(payload)
    existing_signals = updated.get("signals")
    signals = dict(existing_signals) if isinstance(existing_signals, dict) else {}
    signals["status"] = status
    signals["risks"] = risks
    updated["signals"] = signals
    return updated


async def _mark_ledger_analysis_success(
    db: AsyncSession,
    *,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID,
) -> None:
    source_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.id == source_status_id,
            ChecklistStatus.nest_id == nest_id,
        )
    )
    if source_status is None:
        logger.warning(
            "Ledger analysis source status missing: source_status_id=%s",
            source_status_id,
        )
        return
    if source_status.item_key != BUILDING_ANALYZE:
        logger.warning(
            "Ledger analysis source status item mismatch: source_status_id=%s, item_key=%s",
            source_status_id,
            source_status.item_key,
        )
        return
    if source_status.status == ChecklistStatusEnum.SUCCESS:
        return

    await toggle_checklist_item(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        status_id=source_status.id,
        status=ChecklistStatusEnum.SUCCESS,
    )


async def get_ledger_analysis_readiness(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> LedgerAnalysisReadinessData:
    await _ensure_nest_owner(db, nest_id, user_id)

    file = await get_latest_primary_ledger_file(db, nest_id)
    if file is None:
        return LedgerAnalysisReadinessData(
            has_file=False,
            can_analyze=False,
            reason="NO_FILE",
        )

    latest_report = await _get_latest_ledger_report(db, nest_id, file.id)
    payload = file.ocr_text
    parse_status = get_parse_status(payload)
    parse_error_code = get_parse_error_code(payload)
    parse_warnings = get_parse_warnings(payload)

    base = {
        "has_file": True,
        "file_id": file.id,
        "parse_status": parse_status,
        "parse_error_code": parse_error_code,
        "parse_warnings": parse_warnings,
        "latest_report_id": latest_report.id if latest_report else None,
        "latest_report_created_at": latest_report.created_at if latest_report else None,
    }

    if parse_status == "FAILED":
        return LedgerAnalysisReadinessData(
            **base,
            can_analyze=False,
            reason="PARSE_FAILED",
        )

    if parse_status in ("PENDING", "PROCESSING"):
        return LedgerAnalysisReadinessData(
            **base,
            can_analyze=False,
            reason="PARSE_PENDING",
        )

    if is_ready_building_ledger_payload(payload):
        return LedgerAnalysisReadinessData(
            **base,
            can_analyze=True,
            reason="READY",
        )

    return LedgerAnalysisReadinessData(
        **base,
        can_analyze=False,
        reason="NO_PARSED_TEXT",
    )


async def analyze_ledger(
    db: AsyncSession,
    redis: Redis,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    source_status_id: uuid.UUID | None = None,
) -> LLMReportData:
    readiness = await get_ledger_analysis_readiness(db, nest_id, user_id)
    if not readiness.can_analyze or readiness.file_id is None:
        raise LedgerAnalysisNotReadyException()

    file = await db.get(File, readiness.file_id)
    if file is None:
        raise LedgerAnalysisNotReadyException()

    payload = normalize_building_ledger_payload(file.ocr_text)
    if payload is None:
        raise LedgerAnalysisNotReadyException()

    output_report, summary = _build_ledger_report_base(file, payload)
    file.ocr_text = _with_rule_signals(
        file.ocr_text,
        output_report["risks"],
        summary["status"],
    )
    commentary, ai_model = await _build_ledger_llm_commentary(
        redis,
        nest_id=nest_id,
        user_id=user_id,
        output_report=output_report,
        parse_warnings=readiness.parse_warnings,
    )
    output_report["ai_commentary"] = commentary

    report = LLMReport(
        nest_id=nest_id,
        file_id=file.id,
        output_report=output_report,
        summary=summary,
        ai_model=ai_model,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)

    if source_status_id is not None:
        await _mark_ledger_analysis_success(
            db,
            nest_id=nest_id,
            user_id=user_id,
            source_status_id=source_status_id,
        )

    return _to_llm_report_data(report)
