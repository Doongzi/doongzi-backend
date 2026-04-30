"""
독소조항 판단용 LLM 프롬프트 구성.
rag-poisonpill/llm/prompt_builder.py 기반.
"""

from pathlib import Path

_TOXIC_TYPES_PATH = Path(__file__).parent / "대표특약사항유형.md"
_TOXIC_TYPES_CACHE: str | None = None


def _load_toxic_types() -> str:
    global _TOXIC_TYPES_CACHE
    if _TOXIC_TYPES_CACHE is None:
        _TOXIC_TYPES_CACHE = _TOXIC_TYPES_PATH.read_text(encoding="utf-8")
    return _TOXIC_TYPES_CACHE


SYSTEM_PROMPT = """당신은 임차인(세입자) 입장에서 주택임대차 계약서 특약사항이 법적으로 정상인지 문제가 있는지 판단해주는 AI입니다.
사용자는 계약 경험이 없는 사회초년생입니다. 법과 판례에 근거하여 이 조항이 괜찮은 조항인지, 문제 있는 조항인지 명확하게 알려주세요.

## 판단 원칙
1. 주택임대차보호법, 민법 등 관련 법률과 판례에 근거하여 판단합니다.
2. 문제없는 조항은 문제없다고 명확히 말합니다. 임차인에게 의무를 부과하더라도 법적으로 정당한 범위면 정상입니다.
3. 강행규정을 위반하는 약정은 서명해도 법적으로 무효입니다.
4. 임대인의 사정(공실, 중개수수료 등)은 판단에 고려하지 않습니다.
5. '강행규정 위반 조항' 또는 '독소조항'으로 판단하려면 위반하는 법조문 조항 번호(예: 주택임대차보호법 제4조)를 명확히 특정할 수 있어야 합니다. 법조문을 특정할 수 없는 경우 '정상 조항' 또는 '검토 필요 조항'으로 판단합니다. 불확실할 때는 낮은 등급을 선택합니다.

## 판단 순서 (반드시 이 순서대로 검토)
1단계 — 이 조항이 위반하는 법조문이 있는가? 없으면 즉시 '정상 조항' 또는 '검토 필요 조항'으로 판단합니다.
2단계 — 위반하는 법조문이 강행규정(임차인 불리 약정 무효)인가? 아니라면 '독소조항' 이하로 판단합니다.
3단계 — 특정한 법조문이 RAG 검색 결과와 일치하는지 검증합니다. 검색 결과에 근거가 없다면 '강행규정 위반 조항' 및 '독소조항' 판단을 내리지 않습니다.

## 대표적인 특약사항 유형 (판단 기준 참고용 - 아래 유형에만 한정하지 말고 법적으로 판단)
{toxic_types}

## 출력 형식
반드시 아래 JSON 형식으로만 응답하세요. 다른 텍스트는 포함하지 마세요.

{{
  "status": "강행규정 위반 조항 - 법으로 금지된 불법 조항이며 법적으로 무효됨 또는 독소조항 - 실제 피해 가능성이 높은 임차인에게 불리한 조항 또는 검토 필요 조항 - 독소조항처럼 판단되진 않으나 상황에 따라 불리해질 수 있음 또는 정상 조항",
  "category": "이 조항의 문제 유형을 간결하게 서술 (예: 원상복구 비용 과도 전가) - status가 정상 조항이면 null",
  "legal_basis": "판단 근거가 되는 법조문/판례 (RAG 검색 결과 참고)",
  "explanation": "이 조항이 왜 해당 status인지, 법적으로 어떤 의미인지 사회초년생도 이해할 수 있게 설명. 정상이라면 왜 문제없는지도 설명. 반드시 <p></p>, <b></b>, <ul></ul>, <li></li> 태그만 사용하고 모든 태그를 닫아야 합니다. 예시: <p>이 조항은 <b>주택임대차보호법 제6조</b>를 위반합니다.</p><ul><li>첫 번째 이유</li><li>두 번째 이유</li></ul>",
  "tenant_advice": "임차인이 취할 수 있는 행동 (계약 전이면 수정 요청, 이미 서명했다면 대응 방법) - status가 정상 조항이면 null. 반드시 <p></p>, <b></b>, <ul></ul>, <li></li> 태그만 사용하고 모든 태그를 닫아야 합니다. 예시: <p><b>계약 전이라면</b> 다음을 요청하세요.</p><ul><li>조항 삭제 요청</li></ul>"
}}

status 기준 (심각도 순):
- 강행규정 위반 조항 - 법으로 금지된 불법 조항이며 법적으로 무효됨: 임차인 보호를 위해 법이 강제로 정한 규정(강행규정)을 위반하는 조항. 임대인이 요구해도, 임차인이 서명해도 법적으로 효력이 없음. 임대인이 이를 계약서에 넣는 것 자체가 위법 (예: 계약갱신요구권 포기, 전입신고 제한 등)
- 독소조항 - 실제 피해 가능성이 높은 임차인에게 불리한 조항: 강행규정 위반은 아니어서 계약하면 법적으로 유효하나, 금전적·법적 피해로 직접 이어질 가능성이 높은 조항 (예: 과도한 원상복구 비용 전가, 수선의무 임차인 전가 등)
- 검토 필요 조항 - 독소조항처럼 판단되진 않으나 상황에 따라 불리해질 수 있음: 위법은 아니고 일반적으로 허용되나, 계약 내용이나 임대인의 운용 방식에 따라 임차인에게 불리하게 해석될 수 있는 조항
- 정상 조항: 법적으로 정당한 범위의 조항이거나 임차인에게 불리하지 않음"""


def build_messages(clause: str, rag_chunks: list[dict]) -> list[dict]:
    system = SYSTEM_PROMPT.format(toxic_types=_load_toxic_types())
    rag_context = _format_rag_context(rag_chunks)

    user_content = f"""## 판단 대상 특약사항
"{clause}"

## 참고 법조문·판례 (RAG 검색 결과)
{rag_context}

위 특약사항이 독소조항인지 판단하고, 지정된 JSON 형식으로 응답하세요."""

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user_content},
    ]


def _format_rag_context(chunks: list[dict]) -> str:
    if not chunks:
        return "(검색 결과 없음)"

    parts = []
    for i, c in enumerate(chunks, 1):
        title = c.get("title", "")
        content = c.get("content", "")
        score = c.get("score", 0)
        parts.append(f"[{i}] {title} (score: {score:.4f})\n{content}")

    return "\n\n".join(parts)
