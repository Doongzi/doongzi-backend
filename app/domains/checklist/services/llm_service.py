"""
등기부등본 OCR JSON → LLM 분석 → LLMReport 저장 서비스.

흐름:
  1. nest/user 권한 검증
  2. REGISTRY 파일 및 ocr_text 확인
  3. OCR JSON 압축 (토큰 절감)
  4. 등기부 유형 판별 → 유형별 프롬프트 구성
  5. GMS OpenAI-compatible API 호출
  6. LLMReport 저장 및 반환
"""

import json
import logging
import re
import uuid
from datetime import date
from typing import Any

import openai
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.alerting import send_discord_alert
from app.core.config import get_settings
from app.domains.checklist.exceptions import (
    FileNotFoundException,
    LLMAPIException,
    LLMCooldownException,
    LLMRateLimitException,
    LLMResponseParseException,
    LLMUserRateLimitException,
    OcrNotReadyException,
    RegistryReissueNotReadyException,
)
from app.domains.checklist.factory.item_keys import REGISTRY_ANALYZE
from app.domains.checklist.llm.client import get_llm_client
from app.domains.checklist.schemas import LLMReportData
from app.domains.checklist.services.checklist_service import toggle_checklist_item
from app.domains.checklist.services.reissue_service import SOURCE_TARGET_ITEM_KEY_MAP
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File, LLMReport
from app.models.checklist import ChecklistStatus
from app.models.enums import (
    ChecklistStatusEnum,
    DocumentTypeEnum,
    RegistryChangeStatusEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest

logger = logging.getLogger("checklist.llm.service")


def _is_reissue_analysis_task(task: IssuanceTask) -> bool:
    return (
        task.document_type == DocumentTypeEnum.REGISTRY
        and task.source_status_id is not None
        and task.change_status is not None
    )


async def _get_reissue_task_for_analysis(
    db: AsyncSession,
    *,
    nest_id: uuid.UUID,
    reissue_task_id: uuid.UUID,
) -> IssuanceTask:
    task = await db.scalar(
        select(IssuanceTask).where(
            IssuanceTask.id == reissue_task_id,
            IssuanceTask.nest_id == nest_id,
        )
    )
    if task is None or not _is_reissue_analysis_task(task):
        raise RegistryReissueNotReadyException()
    if (
        task.status != TaskStatusEnum.SUCCESS
        or task.file_id is None
        or task.change_status != RegistryChangeStatusEnum.CHANGED
        or task.source_item_key not in SOURCE_TARGET_ITEM_KEY_MAP
    ):
        raise RegistryReissueNotReadyException()
    return task


async def _mark_reissue_reanalysis_success(
    db: AsyncSession,
    *,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    reissue_task: IssuanceTask,
) -> None:
    source_item_key = reissue_task.source_item_key
    if source_item_key not in SOURCE_TARGET_ITEM_KEY_MAP:
        logger.warning(
            "Reissue reanalysis target item key missing: task_id=%s, source_item_key=%s",
            reissue_task.id,
            source_item_key,
        )
        return

    target_item_key = SOURCE_TARGET_ITEM_KEY_MAP[source_item_key]
    target_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.nest_id == nest_id,
            ChecklistStatus.item_key == target_item_key,
        )
    )
    if target_status is None:
        logger.warning(
            "Reissue reanalysis target status missing: task_id=%s, target_item_key=%s",
            reissue_task.id,
            target_item_key,
        )
        return
    if target_status.status == ChecklistStatusEnum.SUCCESS:
        return

    await toggle_checklist_item(
        db=db,
        nest_id=nest_id,
        user_id=user_id,
        status_id=target_status.id,
        status=ChecklistStatusEnum.SUCCESS,
    )


async def _mark_registry_analysis_success(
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
            "Registry analysis source status missing: source_status_id=%s",
            source_status_id,
        )
        return
    if source_status.item_key != REGISTRY_ANALYZE:
        logger.warning(
            "Registry analysis source status item mismatch: source_status_id=%s, item_key=%s",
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


async def _rollback_llm_limit(
    redis: Redis,
    *,
    rate_key: str,
    cooldown_key: str,
) -> None:
    """
    Input:
        redis (Redis): 비동기 Redis 클라이언트
        rate_key (str): 유저 rate limit 카운터 키
        cooldown_key (str): 둥지 cooldown 키

    Output:
        None

    Description:
        - LLM 호출 단계에서 실패한 경우 사용자 quota·cooldown 소모를 best-effort로 되돌립니다.
        - rate_key, cooldown_key 모두 1 감소시키고 결과가 0 이하이면 키를 삭제합니다.
        - Redis 예외는 삼키고 경고 로그만 남깁니다 (rollback 실패가 호출자 흐름을 막지 않도록).
    """
    try:
        next_rate = await redis.decr(rate_key)
        if next_rate <= 0:
            await redis.delete(rate_key)
        next_cooldown = await redis.decr(cooldown_key)
        if next_cooldown <= 0:
            await redis.delete(cooldown_key)
    except Exception:
        logger.warning(
            "Failed to rollback LLM limit keys: rate_key=%s, cooldown_key=%s",
            rate_key,
            cooldown_key,
            exc_info=True,
        )


# ────────────────────────────────────────────────────────────────
# OCR JSON 전처리
# ────────────────────────────────────────────────────────────────


def _compress_cell(cell: dict, row_status: str) -> dict | None:
    """
    Input:
        cell (dict): OCR 셀 데이터. text_active / text_canceled 키를 가질 수 있음
        row_status (str): 행 전체의 말소 상태 ("active" | "canceled" | "partial")

    Output:
        dict | None: 유효 내용이 있으면 {"현재유효": ...} 또는 {"말소내용": ...} 또는 둘 다 포함한 dict 반환.
                     내용이 없으면 None 반환.

    Description:
        - row_status에 따라 셀 값을 LLM이 이해하기 쉬운 semantic key로 변환합니다.
        - 내용이 없는 셀은 None을 반환하여 압축 시 제거됩니다.
    """
    text_active = cell.get("text_active", "").strip()
    text_canceled = cell.get("text_canceled", "").strip()

    if row_status == "active":
        return {"현재유효": text_active} if text_active else None
    if row_status == "canceled":
        return {"말소내용": text_canceled} if text_canceled else None

    # partial
    result = {}
    if text_active:
        result["현재유효"] = text_active
    if text_canceled:
        result["말소내용"] = text_canceled
    return result if result else None


def _compress_ocr_json(ocr_json: dict) -> dict:
    """
    Input:
        ocr_json (dict): 원본 OCR JSON. sections 배열 안에 rows, data(셀) 구조를 가짐

    Output:
        dict: 압축된 OCR JSON. 불필요한 필드 제거 및 빈 셀/빈 행/빈 섹션 제외

    Description:
        - source, text_all, raw_section_text 등 LLM에 불필요한 필드를 제거합니다.
        - 내용이 없는 셀은 제외하고, 결과적으로 빈 행·빈 섹션도 제외합니다.
        - 각 셀은 _compress_cell()을 통해 현재유효/말소내용 key로 변환됩니다.
        - 토큰 절감 목적으로 LLM 호출 전 전처리 단계에서 사용됩니다.
    """
    compressed_sections = []

    for section in ocr_json.get("sections", []):
        compressed_rows = []

        for row_position, row in enumerate(section.get("rows", [])):
            row_status = row.get("row_status", "active")
            compressed_data = {}

            for col_name, cell in row.get("data", {}).items():
                value = _compress_cell(cell, row_status)
                if value is not None:
                    compressed_data[col_name] = value

            if compressed_data:
                compressed_rows.append(
                    {
                        "row_index": row.get("row_index", row_position),
                        "row_status": row_status,
                        "data": compressed_data,
                    }
                )

        if compressed_rows:
            compressed_sections.append(
                {
                    "section": {"name": section["section"]["name"]},
                    "rows": compressed_rows,
                }
            )

    return {
        "document_id": ocr_json.get("document_id"),
        "sections": compressed_sections,
    }


# ────────────────────────────────────────────────────────────────
# OCR 상태 분석 (LLM 응답 사후 보정용)
# ────────────────────────────────────────────────────────────────

_KOREAN_DATE_RE = re.compile(
    r"(?P<year>\d{4})\s*년\s*(?P<month>\d{1,2})\s*월\s*(?P<day>\d{1,2})\s*일"
)
_NUMERIC_DATE_RE = re.compile(
    r"(?P<year>\d{4})\s*[.\-/]\s*(?P<month>\d{1,2})\s*[.\-/]\s*(?P<day>\d{1,2})"
)

_SEPARATE_REGISTRATION_EXISTS_RE = re.compile(r"별도\s*등기\s*있\s*음")
_SEPARATE_REGISTRATION_CANCEL_RE = re.compile(r"별도\s*등기\s*말\s*소")

# 말소 행에서 "N번" 또는 "제N번" 형태의 대상 순위번호를 추출
_CANCEL_REF_RE = re.compile(r"(?:제\s*)?(\d+(?:-\d+)?)\s*번")

_GABGU = frozenset({"갑구(소유권에 관한 사항)"})
_EULGU = frozenset({"을구(소유권 이외의 권리에 관한 사항)"})
_GABGU_EULGU = _GABGU | _EULGU

# creates: 새 권리를 만드는 등기 (이전·변경은 기존 권리 수정이므로 제외)
# cancels: 기존 권리를 소멸시키는 등기
# sections: 이 권리가 등장하는 섹션만 스캔 — 공동담보목록·표제부 참조 문구 오탐 방지
_RIGHT_EVENT_SPECS: tuple[dict, ...] = (
    {
        "path": ("집정보", "소유권침해내역", "가압류"),
        "sections": _GABGU,
        "creates": (r"가압류",),
        "cancels": (r"가압류.*(말소|해제|취하|취소)",),
    },
    {
        "path": ("집정보", "소유권침해내역", "압류"),
        "sections": _GABGU,
        "creates": (r"(?<!가)압류", r"공매공고"),
        "cancels": (r"(?<!가)압류.*(말소|해제|취하|취소)", r"공매공고.*(말소|취소)"),
    },
    {
        "path": ("집정보", "소유권침해내역", "가등기"),
        "sections": _GABGU,
        "creates": (r"가등기",),
        "cancels": (r"가등기.*(말소|해제|취하|취소)",),
    },
    {
        "path": ("집정보", "소유권침해내역", "환매특약"),
        "sections": _GABGU,
        "creates": (r"환매특약",),
        "cancels": (r"환매특약.*(말소|해제|소멸|취소)",),
    },
    {
        "path": ("집정보", "소유권침해내역", "가처분"),
        "sections": _GABGU,
        # "가처분등기의 촉탁으로 인하여" 같은 소유권 이전 사유 문구에서 오탐 방지
        "creates": (r"(?<!\w)가처분(?!\w)",),
        "cancels": (r"가처분.*(말소|해제|취하|취소)",),
    },
    {
        "path": ("집정보", "소유권침해내역", "질권"),
        "sections": _EULGU,
        # "질권설정등기" 형태(별도등기 참조 문구)에서 오탐 방지
        "creates": (
            r"(?<!\w)질권설정(?!\w)",
            r"전세권을\s*목적으로\s*한\s*저당권설정(?!\w)",
        ),
        "cancels": (r"질권.*(말소|해제|소멸|취소)", r"저당권.*(말소|해제|소멸|취소)"),
    },
    {
        "path": ("집정보", "소유권외권리사항", "근저당권"),
        "sections": _EULGU,
        # 이전·변경은 기존 근저당의 수정이므로 creates에서 제외
        "creates": (r"근저당권설정",),
        "cancels": (r"근저당권.*(말소|해제|소멸|취소)",),
    },
    {
        "path": ("집정보", "소유권외권리사항", "신탁등기"),
        "sections": _GABGU_EULGU,
        # 신탁이 단독 행으로 등장할 때만 등기 생성으로 인식:
        # "무궁화신탁"(회사명), "신탁원부", "갑구 N번 신탁 등기"(별도등기 참조) 등 오탐 방지
        "creates": (r"(?:^|\n)신탁\s*(?:\n|$)",),
        "cancels": (r"신탁.*(말소|해제|종료|취소)", r"신탁재산.*귀속"),
    },
    {
        "path": ("집정보", "소유권외권리사항", "전세권"),
        "sections": _EULGU,
        "creates": (r"전세권설정",),
        "cancels": (r"전세권.*(말소|해제|소멸|취소)",),
    },
    {
        "path": ("집정보", "소유권외권리사항", "지상권"),
        "sections": _EULGU,
        "creates": (r"(?<!구분)지상권설정",),
        "cancels": (r"(?<!구분)지상권.*(말소|해제|소멸|취소)",),
    },
    {
        "path": ("집정보", "소유권외권리사항", "구분지상권"),
        "sections": _EULGU,
        "creates": (r"구분지상권설정",),
        "cancels": (r"구분지상권.*(말소|해제|소멸|취소)",),
    },
    {
        "path": ("집정보", "소유권외권리사항", "지역권"),
        "sections": _EULGU,
        "creates": (r"지역권설정",),
        "cancels": (r"지역권.*(말소|해제|소멸|취소)",),
    },
    {
        "path": ("집정보", "경매공매내역"),
        "sections": _GABGU,
        "creates": (r"임의경매개시결정", r"강제경매개시결정", r"공매공고"),
        # "임의경매로 인한 매각"은 소유권이전·근저당 말소 등의 등기원인으로도 쓰이므로 제외.
        # 경매개시결정이 완료되면 해당 행이 row_status=canceled로 처리되어 이미 history에 반영됨.
        "cancels": (
            r"경매.*(말소|취하|취소)",
            r"공매공고.*(말소|취하|취소)",
        ),
    },
    {
        "path": ("보증금관련분쟁이력", "임차권등기명령"),
        "sections": _EULGU,
        "creates": (r"임차권등기명령", r"임차권등기", r"주택임차권"),
        "cancels": (
            r"임차권등기.*(말소|해제|취하|취소)",
            r"주택임차권.*(말소|해제|취하|취소)",
        ),
    },
)


def _matches_any(text: str, patterns: tuple[str, ...]) -> bool:
    # DOTALL: OCR 텍스트에 개행이 섞여 있어도 .* 가 줄을 넘어 매칭되도록 함
    return any(re.search(p, text, re.DOTALL) for p in patterns)


def _extract_first_date(text: str) -> str | None:
    for pattern in (_KOREAN_DATE_RE, _NUMERIC_DATE_RE):
        m = pattern.search(text)
        if not m:
            continue
        y, mo, d = int(m.group("year")), int(m.group("month")), int(m.group("day"))
        try:
            date(y, mo, d)
        except ValueError:
            continue
        return f"{y:04d}-{mo:02d}-{d:02d}"
    return None


def _join_row_texts(row: dict, key: str) -> str:
    texts = [
        str(cell.get(key, "")).strip()
        for cell in row.get("data", {}).values()
        if isinstance(cell, dict) and cell.get(key, "").strip()
    ]
    return "\n".join(texts)


def _iter_rows(ocr_json: dict, target_sections: frozenset[str] | None = None):
    for section in ocr_json.get("sections", []):
        if target_sections is not None:
            name = section.get("section", {}).get("name", "")
            if name not in target_sections:
                continue
        yield from section.get("rows", [])


def _get_row_seq_no(row: dict) -> str | None:
    """압축된 row에서 순위번호 값을 반환합니다. 없으면 None."""
    cell = row.get("data", {}).get("순위번호", {})
    if not isinstance(cell, dict):
        return None
    raw = (cell.get("현재유효") or cell.get("말소내용") or "").strip()
    token = raw.split()[0] if raw else ""
    return token if token else None


def _detect_right_event_state(ocr_json: dict, spec: dict) -> dict[str, int]:
    """
    rows 배열을 등기 시간순(위→아래)으로 순회하며 권리의 현재 건수와 과거 이력 건수를 산출합니다.

    순위번호 단위로 개별 권리를 추적합니다.
    - 말소내용에 creates 패턴 → 해당 순위번호를 history로 등록
    - 현재유효에 creates 패턴 → 해당 순위번호를 active로 등록
    - 현재유효에 cancels 패턴 → "N번 XXX말소" 텍스트에서 N을 파싱해
      해당 순위번호만 history로 전환 (다른 active 권리에 영향 없음)

    섹션 필터(spec["sections"])로 갑구/을구만 스캔해
    공동담보목록·표제부 참조 문구에 의한 오탐을 방지합니다.
    """
    creates_patterns = spec["creates"]
    cancel_patterns = spec["cancels"]
    target_sections = spec.get("sections")

    # 순위번호 → sentinel (현재 유효한 권리만 보관)
    rights: dict[str, None] = {}
    history_count = 0
    _anon = 0  # 순위번호 없는 행을 위한 익명 키 카운터

    for row in _iter_rows(ocr_json, target_sections):
        if row.get("row_status") == "canceled":
            continue  # 찍찍 그어진 행은 이미 말소됨 — 텍스트 분석 불필요

        active_text = _join_row_texts(row, "현재유효")
        seq_no = _get_row_seq_no(row)

        if _matches_any(active_text, cancel_patterns):
            # "N번 XXX말소" 행 — 해당 순위번호 권리만 제거
            m = _CANCEL_REF_RE.search(active_text)
            if m:
                rights.pop(m.group(1), None)
            else:
                # 순위번호 없는 말소: 가장 최근 active를 fallback으로 제거
                for k in reversed(list(rights)):
                    del rights[k]
                    break
            history_count += 1
        elif _matches_any(active_text, creates_patterns):
            key = seq_no if seq_no else f"_a{_anon}"
            rights[key] = None
            if not seq_no:
                _anon += 1

    return {"active_count": len(rights), "history_count": history_count}


def _get_nested_dict(
    root: dict[str, Any], path: tuple[str, ...]
) -> dict[str, Any] | None:
    current: Any = root
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current if isinstance(current, dict) else None


def _correct_right_item_to_history(item: dict[str, Any], history_count: int) -> None:
    """
    OCR 분석상 현재 유효한 권리가 없는(active_count=0) 항목에 대해
    LLM이 현재 내역에 잘못 넣은 항목을 말소이력으로 이동하고 건수를 0으로 보정합니다.
    """
    current_entries = item.get("내역") if isinstance(item.get("내역"), list) else []

    history = item.get("말소이력")
    if not isinstance(history, dict):
        history = {"건수": 0, "내역": []}
        item["말소이력"] = history

    history_entries = list(
        history.get("내역") if isinstance(history.get("내역"), list) else []
    )

    # 현재 내역 항목을 말소이력에 병합 (중복 제거)
    if current_entries:
        existing_fps = {
            "|".join(f"{k}={v}" for k, v in sorted(e.items()))
            for e in history_entries
            if isinstance(e, dict)
        }
        for entry in current_entries:
            if not isinstance(entry, dict):
                continue
            fp = "|".join(f"{k}={v}" for k, v in sorted(entry.items()))
            if fp not in existing_fps:
                history_entries.append(entry)
                existing_fps.add(fp)

    item["건수"] = 0
    item["내역"] = []
    history["내역"] = history_entries
    history["건수"] = len(history_entries)


def _detect_separate_registration_state(ocr_json: dict) -> dict[str, Any] | None:
    """
    표제부(대지권의 표시) 섹션의 active 행만 순회해 별도등기 유효 여부를 결정합니다.

    - active 행에 "별도등기 있음" → exists = True
    - active 행에 "별도등기말소" → exists = False (이후 행이 앞선 기재를 해소)
    - canceled 행은 스킵 (이미 말소된 내용)
    관련 기재가 없으면 None 반환.
    """
    _PYOJEBB = frozenset({"표제부(대지권의 표시)"})
    has_evidence = False
    currently_exists = False
    saw_cancel = False
    cancel_date: str | None = None

    for row in _iter_rows(ocr_json, _PYOJEBB):
        if row.get("row_status") == "canceled":
            continue

        active_text = _join_row_texts(row, "현재유효")

        if _SEPARATE_REGISTRATION_CANCEL_RE.search(active_text):
            has_evidence = True
            currently_exists = False
            saw_cancel = True
            cancel_date = _extract_first_date(active_text) or cancel_date
            continue

        if _SEPARATE_REGISTRATION_EXISTS_RE.search(active_text):
            has_evidence = True
            currently_exists = True

    if not has_evidence:
        return None

    if currently_exists:
        return {
            "exists": True,
            "note": "현재 유효한 별도등기 있음 기재가 확인됨. 토지 등기부 별도 확인 필요.",
        }

    note = (
        f"과거 별도등기가 있었으나 {cancel_date} 말소됨"
        if saw_cancel and cancel_date
        else "과거 별도등기가 있었으나 현재 유효한 별도등기말소 기재가 확인됨"
        if saw_cancel
        else "별도등기 관련 기재가 확인됨"
    )
    return {"exists": False, "note": note}


def _recalculate_summary(output_report: dict[str, Any]) -> None:
    """
    권리 항목 보정 후 종합평가(선순위채권합계·위험등급·계약판단)를 재계산합니다.
    한줄요약·설명은 _regenerate_summary_narrative에서 LLM으로 별도 재생성합니다.
    """
    summary = output_report.get("종합평가")
    if not isinstance(summary, dict):
        return

    def _count(path: tuple[str, ...]) -> int:
        item = _get_nested_dict(output_report, path)
        return int(item.get("건수", 0) or 0) if item else 0

    # 선순위채권합계 재계산
    total, has_amount = 0, False
    for path, key in (
        (("집정보", "소유권외권리사항", "근저당권"), "채권최고액"),
        (("집정보", "소유권외권리사항", "전세권"), "전세금액"),
        (("보증금관련분쟁이력", "임차권등기명령"), "보증금"),
    ):
        item = _get_nested_dict(output_report, path)
        if item:
            for e in item.get("내역", []):
                amt = e.get(key)
                if isinstance(amt, (int, float)):
                    total += amt
                    has_amount = True
    summary["선순위채권합계"] = total if has_amount else None

    # 위험등급·계약판단 재계산 (프롬프트 룰 코드화)
    has_auction = _count(("집정보", "경매공매내역")) > 0
    has_seizure = _count(("집정보", "소유권침해내역", "압류")) > 0
    has_provisional = _count(("집정보", "소유권침해내역", "가압류")) > 0
    has_lien = _count(("보증금관련분쟁이력", "임차권등기명령")) > 0
    has_mortgage = _count(("집정보", "소유권외권리사항", "근저당권")) > 0

    if (has_auction and has_lien) or (has_auction and has_seizure and has_provisional):
        risk, judgment = "매우위험", "계약 불가"
    elif has_auction or has_seizure or has_provisional:
        risk = "위험"
        judgment = "계약 불가" if has_lien else "계약 보류"
    elif has_lien:
        risk, judgment = "위험", "계약 불가"
    elif has_mortgage:
        risk, judgment = "주의", "주의 후 계약"
    else:
        risk, judgment = "안전", "계약 가능"

    summary["위험등급"] = risk
    summary["계약판단"] = judgment


def _apply_registry_state_overrides(
    output_report: dict[str, Any],
    ocr_json: dict,
) -> bool:
    """
    LLM 응답을 저장 전에 OCR 분석 결과로 보정합니다.

    보정 조건: active_count=0이고 history_count>0인 항목만 처리합니다.
    보정이 발생한 경우 종합평가도 재계산합니다.
    반환값: 권리 항목 보정이 한 건이라도 발생했으면 True (한줄요약·설명 재생성 트리거용)
    """
    any_corrected = False
    for spec in _RIGHT_EVENT_SPECS:
        state = _detect_right_event_state(ocr_json, spec)
        if state["active_count"] > 0 or state["history_count"] == 0:
            continue

        item = _get_nested_dict(output_report, spec["path"])
        if item is None:
            continue

        _correct_right_item_to_history(item, state["history_count"])
        any_corrected = True

    if any_corrected:
        _recalculate_summary(output_report)

    sep = _detect_separate_registration_state(ocr_json)
    if sep is None:
        return any_corrected

    prop = output_report.get("물건정보")
    if not isinstance(prop, dict):
        prop = {}
        output_report["물건정보"] = prop

    prop["별도등기여부"] = sep["exists"]
    prop["별도등기비고"] = sep["note"]

    return any_corrected


# ────────────────────────────────────────────────────────────────
# 보정 후 한줄요약·설명 재생성
# ────────────────────────────────────────────────────────────────

_ITEM_DISPLAY_NAMES: dict[tuple[str, ...], str] = {
    ("집정보", "소유권침해내역", "가압류"): "가압류",
    ("집정보", "소유권침해내역", "압류"): "압류",
    ("집정보", "소유권침해내역", "가등기"): "가등기",
    ("집정보", "소유권침해내역", "환매특약"): "환매특약",
    ("집정보", "소유권침해내역", "가처분"): "가처분",
    ("집정보", "소유권침해내역", "질권"): "질권",
    ("집정보", "소유권외권리사항", "근저당권"): "근저당권",
    ("집정보", "소유권외권리사항", "신탁등기"): "신탁등기",
    ("집정보", "소유권외권리사항", "전세권"): "전세권",
    ("집정보", "소유권외권리사항", "지상권"): "지상권",
    ("집정보", "소유권외권리사항", "구분지상권"): "구분지상권",
    ("집정보", "소유권외권리사항", "지역권"): "지역권",
    ("집정보", "경매공매내역"): "경매·공매",
    ("보증금관련분쟁이력", "임차권등기명령"): "임차권등기명령",
}

_NARRATIVE_DEVELOPER_PROMPT = """당신은 등기부등본 분석 결과를 바탕으로 종합평가 문구를 작성하는 어시스턴트입니다.

[한줄요약 작성 기준]
- 위험등급 + 가장 중요한 위험 1가지를 한 문장으로 요약하세요.
- 위험 있음: "[위험 요소]이 있어 보증금 반환에 주의가 필요해요." 형태
- 위험 없음: "현재 특별한 권리 침해 없이 비교적 안전한 상태예요." 형태

[설명 작성 기준]
- 부동산 지식이 없는 사회초년생도 이해할 수 있는 쉬운 말로 2~3문장 서술하세요.
- 항목별 현황의 각 항목은 아래 케이스에 따라 서술하세요.
  ① 건수=0, 말소이력건수=0 → 언급 불필요
  ② 건수=0, 말소이력건수>0 → "현재는 [항목명]이 없지만, 과거에 N회 발생한 이력이 있어요. [주의사항]."
  ③ 건수>0, 말소이력건수=0 → "[항목명]이 현재 N건 있어요. [위험 의미와 행동]."
  ④ 건수>0, 말소이력건수>0 → "[항목명]이 현재 N건 있고, 과거에도 N회 이력이 있어요. [복합 위험]."
- 위험이 없는 경우 어떤 점이 안전한지 근거를 들어 안심시켜주세요.
- 전문 용어는 괄호로 풀어서 설명하세요.

[출력 규칙]
반드시 순수 JSON만 반환하세요. 마크다운 코드블록·설명 텍스트 없이 JSON만 출력하세요.
{"한줄요약": null, "설명": null}"""


def _build_narrative_snapshot(output_report: dict[str, Any]) -> dict[str, Any]:
    summary = output_report.get("종합평가") or {}
    items: dict[str, dict[str, int]] = {}
    for path, display in _ITEM_DISPLAY_NAMES.items():
        item = _get_nested_dict(output_report, path)
        if item is None:
            continue
        count = int(item.get("건수", 0) or 0)
        history = item.get("말소이력") or {}
        history_count = int(history.get("건수", 0) or 0)
        if count > 0 or history_count > 0:
            items[display] = {"건수": count, "말소이력건수": history_count}
    return {
        "위험등급": summary.get("위험등급"),
        "계약판단": summary.get("계약판단"),
        "선순위채권합계": summary.get("선순위채권합계"),
        "항목별_현황": items,
    }


async def _regenerate_summary_narrative(
    output_report: dict[str, Any],
    client: openai.AsyncOpenAI,
    model: str,
) -> None:
    """
    보정으로 인해 건수가 바뀐 경우, 종합평가의 한줄요약·설명을 LLM으로 재생성합니다.
    실패 시 기존 LLM이 생성한 값을 그대로 유지합니다 (best-effort).
    이 호출은 사용자 rate limit·cooldown을 소모하지 않습니다.
    """
    summary = output_report.get("종합평가")
    if not isinstance(summary, dict):
        return

    snapshot = _build_narrative_snapshot(output_report)
    user_prompt = f"""아래 등기부 분석 현황을 바탕으로 한줄요약과 설명을 재작성하세요.

{json.dumps(snapshot, ensure_ascii=False, indent=2)}"""

    try:
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "developer", "content": _NARRATIVE_DEVELOPER_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            response_format={"type": "json_object"},
        )
        result = json.loads(response.choices[0].message.content or "{}")
    except (openai.APIError, json.JSONDecodeError) as e:
        logger.warning("Summary narrative regeneration failed, keeping original: %s", e)
        return

    if result.get("한줄요약"):
        summary["한줄요약"] = result["한줄요약"]
    if result.get("설명"):
        summary["설명"] = result["설명"]

    logger.info("Summary narrative regenerated after state override")


# ────────────────────────────────────────────────────────────────
# 등기부 유형 판별
# ────────────────────────────────────────────────────────────────


def _detect_registry_type(ocr_json: dict) -> str:
    """
    Input:
        ocr_json (dict): 원본 OCR JSON (압축 전). sections[].section.name 필드를 참조함.
                         _compress_ocr_json() 적용 후에는 섹션명이 유실되므로 반드시 압축 전에 호출해야 함.

    Output:
        str: 등기부 유형 ("집합건물" | "일반건물" | "토지" | "미확정")

    Description:
        - 표제부 섹션명으로 등기부 유형을 판별합니다.
        - 집합건물: "표제부(전유부분의 건물의 표시)" 존재
        - 일반건물: "표제부(건물의 표시)" 존재
        - 토지: "표제부(토지의 표시)" 존재
        - 위 섹션명이 모두 없으면 "미확정" 반환 (OCR 인식 실패 가능성)
    """
    section_names = {s["section"]["name"] for s in ocr_json.get("sections", [])}
    if "표제부(전유부분의 건물의 표시)" in section_names:
        return "집합건물"
    if "표제부(건물의 표시)" in section_names:
        return "일반건물"
    if "표제부(토지의 표시)" in section_names:
        return "토지"
    return "미확정"


# ────────────────────────────────────────────────────────────────
# 섹션별 역할 설명 (공통)
# ────────────────────────────────────────────────────────────────

_SECTION_DESCRIPTION = """
입력 JSON은 등기부등본 OCR 결과이며, sections 배열로 구성됩니다.
각 섹션의 역할은 다음과 같습니다:

[표제부 - 건물/토지 기본 정보]
  • 표제부(1동의 건물의 표시)  ← 집합건물 전용
      - 건물 전체의 소재지, 명칭, 구조, 층수, 용도, 연면적
  • 표제부(대지권의 목적인 토지의 표시)  ← 집합건물 전용
      - 건물이 서 있는 토지의 지번, 지목, 면적 (컬럼: 표시번호/소재지번/지목/면적/등기원인)
  • 표제부(전유부분의 건물의 표시)  ← 집합건물 전용
      - 분석 대상 호실의 층수, 호수, 구조, 전용면적
  • 표제부(대지권의 표시)  ← 집합건물 전용
      - 이 호실이 토지에 대해 갖는 대지사용권의 종류와 비율
      - 대지권종류:
          "소유권대지권" = 대지사용권의 법적 성질이 소유권인 경우
          "지상권대지권" = 대지사용권의 법적 성질이 지상권인 경우 (토지소유자와 건물소유자가 다를 가능성 높음)
          "임차권대지권" = 대지사용권의 법적 성질이 임차권인 경우 (토지소유자와 건물소유자가 다를 가능성 높음)
          → 토지소유자 일치 여부는 실제 권리관계 원인을 함께 보아 별도 판단
      - 등기원인 및 기타사항의 "별도등기 있음"은 현재유효 텍스트에 있고, 같은 행 또는 후속 현재유효 행에
        "별도등기말소"가 없을 때만 현재 별도등기 위험으로 판단
      - "별도등기 있음"이 row_status "canceled" 행 또는 "말소내용" 안에만 있으면 과거 이력으로만 보고
        별도등기여부=false
      - 후속 현재유효 행에 "별도등기말소"가 있으면 별도등기여부=false.
        별도등기비고에는 "과거 별도등기가 있었으나 YYYY-MM-DD 말소됨"처럼 말소 이력을 남김
      - 이 섹션이 확인되지 않거나 "대지권 미등기" 표시 → 토지와 건물이 별도 등기부일 가능성 있음. OCR 누락 가능성도 포함하여 별도 확인 필요

  • 표제부(건물의 표시)  ← 일반건물(단독주택·다가구) 전용
      - 컬럼: 표시번호/접수/소재지번 및 건물번호/건물내역/등기원인 및 기타사항
      - 표제부 전체를 이 섹션 하나로 구성. 대지권 섹션 없음. 토지는 별도 등기부

  • 표제부(토지의 표시)  ← 토지 단독 등기부 전용
      - 컬럼: 표시번호/접수/소재지번/지목/면적/등기원인 및 기타사항
      - 접수 컬럼이 있음 ("대지권의 목적인 토지의 표시"와 구분되는 포인트)
      - 건물 정보 없음

[갑구 - 소유권에 관한 사항]
  • 등기목적별 처리:
      - 소유권보존 / 소유권이전 → 현재 소유자. 취득원인: 매매·증여·상속·협의분할에 의한 상속·유증·판결·경매로 인한 매각·공매·수용·교환·대물변제·재산분할·법인합병·명의신탁 해지·취득시효완성 등
      - 공유 소유 → 권리자 및 기타사항에 소유자 2명 이상 + 지분 기재. 소유자수·공유자목록 파싱
      - 신탁 → 수탁자(신탁회사) 명의이전. 실소유자는 위탁자. 신탁원부 번호 파싱. 임대권한 별도 확인 필요
      - 소유권이전청구권 가등기 / 담보가등기 → 소유권 불안정 신호
      - 환매특약 → 매도인이 되살 수 있는 조건부 매매
      - 가압류 → 채권자, 청구금액, 사건번호 파싱
      - 가처분 → 처분 금지 여부
      - 임의경매개시결정 / 강제경매개시결정 → 경매 종류, 채권자, 법원, 사건번호 파싱
      - 압류 / 공매공고 → 처분청(세무서·지자체·국민건강보험공단 등), 등기 원인 파싱
      - 민간임대주택등기 → 임대의무기간·증액제한 특수 조건
  • row_status "canceled" 행 → 말소 이력. 소유자 패턴·경매 이력 분석에만 활용

[을구 - 소유권 이외의 권리에 관한 사항]
  • 등기목적별 처리:
      - 근저당권설정 → 채권최고액, 채무자, 근저당권자 파싱
          ※ "권리자 및 기타사항"에 "공동담보목록 제○호" 기재가 있으면 공동담보목록 섹션에서
            해당 목록번호의 행들을 찾아 근저당권 내역의 공동담보 필드에 채우세요.
      - 근저당권이전 → 채권자 변경. 현재 채권자 갱신
      - 근저당권변경 → 채권최고액·채무자 변경. 금액 재파싱
      - 전세권설정 → 전세금액, 전세권자 파싱 (선순위 채권 합산)
      - 임차권등기 → 보증금, 임차인, 확정일자, 등기명령 사건번호 파싱. 보증금 미반환의 강한 위험 신호. 실제 우선순위는 확정일자·점유 시점 등 별도 판단 필요
      - 지상권설정 → 이용 제한
      - 구분지상권설정 → 지하·공중 특정 범위 이용 제한 (재건축 제한 가능성)
      - 지역권설정 → 통행·수도 등 이용 제한
      - 전세권을 목적으로 한 저당권설정 → 전세권 위 저당권. 전세권자와 실질 채권자가 다를 수 있음
      - 가처분(근저당권말소청구권 보전 등) → 현재 권리에 다툼 신호
  • active 행만 선순위 채권 합산. canceled 행은 제외

[공동담보목록]
  • 동일 근저당에 묶인 여러 부동산 목록. 목록번호(예: 제2021-84호)로 을구 근저당권설정 행과 연결됨
  • 각 행: 일련번호 / 부동산에 관한 권리의 표시(소재지) / 관할등기소명 / 순위번호 / 기타사항/생성원인 / 기타사항/변경소멸
  • row_status "partial": 일련번호 셀이 말소(취소선) + 변경소멸 컬럼에 변경 이유 기재
      - 변경소멸 값: "해지" / "일부포기" / "임의경매로 인한 매각" 등
      - "임의경매로 인한 매각" → 해당 부동산 경매 매각됨. 남은 부동산의 담보 부담 증가 가능
  • 분석 대상 부동산 여부: 소재지가 현재 분석 중인 부동산 주소와 일치하면 분석대상여부=true
  • 해당 목록번호를 참조하는 근저당권 내역의 공동담보 필드에 embed하세요

[매매목록]
  • 공유지분 매매 시 거래 대상 부동산 목록. 목록번호(예: 제2021-612호)로 갑구 소유권이전 행과 연결됨
  • 각 행: 일련번호 / 부동산의 표시(소재지) / 거래가액
  • 이 섹션이 존재하면 소유권이전이 공유지분 일괄 거래였음을 의미
  • 분석 대상 부동산 여부: 소재지가 현재 분석 중인 부동산 주소와 일치하면 분석대상여부=true
  • 해당 목록번호를 참조하는 갑구 소유권이전과 연결되므로 집주인정보의 매매목록 필드에 embed하세요
"""

_JUDGMENT_CRITERIA = """
※ 이 분석은 OCR 결과를 구조화하고 위험 신호를 요약하는 참고용입니다. 법률 자문이 아니며, 권리의 우선순위·보증금 회수 가능성은 전문가 검토가 필요할 수 있습니다.

[생성 순서]
물건정보·집주인정보·보증금관련분쟁이력·집정보를 먼저 추출한 뒤, 그 결과를 바탕으로 종합평가를 작성하세요.

[말소/순서 해석 기준]
등기부는 rows 배열의 위에서 아래 순서(row_index 오름차순)로 권리 변동이 기록됩니다.
항목명 키워드만으로 현재 위험을 판단하지 말고, 반드시 현재유효/말소내용과 후속 행을 함께 보세요.

  - 현재 권리/위험으로 집계할 수 있는 것은 "현재유효" 텍스트에 남아 있는 설정·개시·등기 항목뿐입니다.
  - row_status "canceled" 행과 "말소내용" 안의 텍스트는 과거 이력입니다. 현재 건수/내역에 넣지 말고 말소이력에만 넣으세요.
  - "현재유효" 텍스트라도 등기목적이 말소·해제·취하·취소·소멸·종료이면 앞선 권리를 정리한 이력입니다.
  - 같은 권리 항목에 대해 앞 행에 설정이 있고 뒤 행에 말소가 있으면 뒤 행까지 반영한 최종 상태를 기준으로 건수를 계산하세요.
  - 근저당권이전·근저당권변경은 새 근저당권 설정이 아닙니다. 기존 건수를 유지하세요.
  - 예: "근저당권설정"이 말소내용에 있고 현재유효 행에 "근저당권말소"가 있으면 현재 근저당권 건수는 0.
  - 예: "별도등기 있음"이 말소내용에 있고 후속 현재유효 행에 "별도등기말소"가 있으면 별도등기여부=false.

위험등급 기준 (내부 판단 룰, 법적 기준 아님):
  - "안전": 모든 위험항목 false, 근저당 없음
  - "주의": 근저당 있으나 경매·압류·가압류 없음
  - "위험": 경매·압류·가압류 중 하나 이상 존재
  - "매우위험": 경매 진행 중 + 임차권등기 동시 존재, 또는 복합 위험 다수
위험점수: 안전=1, 주의=2, 위험=3, 매우위험=4

재무위험 합계는 추정치입니다. 실제 배당 우선순위는 등기 순위·확정일자·점유 시점 등에 따라 달라질 수 있습니다.

계약판단 기준:
  - "계약 가능": 특이사항 없음
  - "주의 후 계약": 소액 근저당 등 경미한 위험만 존재
  - "계약 보류": 경매·다수 압류 등 중대 위험 존재 (전문가 검토 권장)
  - "계약 불가": 임차권등기 존재, 또는 경매+압류+가압류 복합 (법률 전문가 검토 필요)

[각 항목 설명 작성 기준]
집정보 내 각 항목(가압류·압류·가등기·환매특약·가처분·질권·근저당권·신탁등기·전세권·
지상권·구분지상권·지역권·경매공매)의 설명 필드는 아래 기준으로 작성하세요.

각 항목의 설명 필드는 스키마에 미리 작성된 고정 텍스트를 그대로 반환하세요. 임의로 수정하지 마세요.

현재 상태(건수, 말소이력)를 바탕으로 한 동적 분석은 종합평가.설명에 반영하세요.
종합평가.설명 작성 시 아래 4가지 경우를 고려하세요.

① 건수=0, 말소이력.건수=0 — 해당 항목 언급 불필요
② 건수=0, 말소이력.건수>0 — "현재는 [항목명]이 없지만, 과거에 N회 발생한 이력이 있어요. [주의사항]."
③ 건수>0, 말소이력.건수=0 — "[항목명]이 현재 N건 있어요. [위험 의미와 행동]."
④ 건수>0, 말소이력.건수>0 — "[항목명]이 현재 N건 있고, 과거에도 N회 이력이 있어요. [복합 위험]."

[종합평가 작성 기준]

한줄요약:
  - 위험등급 + 가장 중요한 위험 1가지를 한 문장으로 요약하세요.
  - 위험 있음: "[위험 요소]이 있어 보증금 반환에 주의가 필요해요." 형태
  - 위험 없음: "현재 특별한 권리 침해 없이 비교적 안전한 상태예요." 형태

설명:
  - 부동산 지식이 없는 사회초년생도 이해할 수 있는 쉬운 말로 2~3문장 서술하세요.
  - 발견된 위험 요소를 실제 내용(채권자, 금액, 날짜)과 연결해서 구체적으로 설명하세요.
  - 위험이 없는 경우 어떤 점이 안전한지 근거를 들어 안심시켜주세요.
  - 전문 용어는 괄호로 풀어서 설명하세요. 예: "근저당(집을 담보로 빌린 돈)"
  - 유형별 컨텍스트에서 안내한 추가 사항(토지 등기부 분리, 다가구 선순위 임차인 등)도 포함하세요.

선순위채권합계:
  - 근저당권 채권최고액 + 전세권 전세금액 + 임차권등기 보증금의 합산 금액(원화 정수)을 반환하세요.
  - 말소된 항목은 제외하세요. 산출 불가 시 null.

[공동담보목록 해석 기준]
근저당권 내역에 공동담보 정보가 있는 경우, 종합평가.설명에 아래 기준으로 포함하세요.
  - 공동담보는 동일한 근저당권이 이 부동산 외 다른 부동산도 함께 담보로 잡고 있다는 의미입니다.
  - 분석대상포함=true이면: "이 근저당권은 공동담보(여러 부동산을 함께 담보로 묶은 형태)로, 다른 부동산 N건과 함께 묶여 있어요. 선순위 담보권의 범위 확인이 필요해요." 형태로 안내하세요.
  - 분석대상포함=false이면: 분석 대상 외 부동산의 담보이므로 언급을 생략하거나 참고 수준으로 짧게 안내하세요.
  - 공동담보 내역의 부동산개수가 많을수록 채권자가 다른 물건에서 먼저 변제받을 수 있어 보수적으로 판단하세요.

[매매목록 해석 기준]
집주인정보에 매매목록 정보가 있는 경우, 종합평가.설명에 아래 기준으로 포함하세요.
  - 매매목록은 소유권 이전 당시 이 부동산이 다른 부동산과 함께 거래된 이력을 나타내는 보조 정보입니다.
  - 근저당권이나 압류처럼 보증금 회수 위험을 직접 의미하지 않으므로, 위험 신호로 강조하지 마세요.
  - 분석대상포함=true이면: "이 부동산은 소유권 이전 당시 다른 부동산과 함께 매매된 이력이 있어요. 소유권 이전 배경을 확인하는 보조 정보이며, 보증금 회수 위험에 직접 영향을 주지는 않아요." 형태로 짧게 안내하세요.
  - 분석대상포함=false이면: 언급 생략.

출력 규칙:
  - 입력 OCR에 명시적으로 존재하지 않는 값은 추정하지 말고 null로 반환하세요.
  - 없는 항목은 빈 배열([]) 또는 null로 채우고 생략하지 마세요.
  - 건수와 내역 배열에는 현재 유효한(말소되지 않은) 항목만 포함하세요.
  - 말소된 항목은 말소이력.건수와 말소이력.내역에만 포함하세요.
  - 건수가 0인 항목의 내역과 말소이력.내역은 반드시 빈 배열([])로 반환하세요. null로 채운 객체를 배열 안에 포함하지 마세요.
  - 선순위채권합계 계산에는 말소된 항목을 포함하지 마세요.
  - 반드시 순수 JSON만 반환하세요. 마크다운 코드블록·설명 텍스트 없이 JSON만 출력하세요.
"""

_SCHEMA_UNIFIED = """
아래 JSON을 그대로 복사한 뒤, 각 필드에 OCR에서 추출한 값을 채워 반환하세요.
필드 키와 구조는 절대 변경하지 마세요. 날짜는 "YYYY-MM-DD", 금액은 원화 정수. OCR에 없는 값은 null.

각 항목의 규칙:
  - 건수: 현재 유효한(말소되지 않은) 항목 수를 정수로 채우세요.
  - 내역/말소이력.내역: 항목이 있으면 아래 [내역 항목 구조]에 정의된 형식으로 채우세요. 항목이 없으면 [] 그대로 두세요.
  - 설명: 스키마에 미리 작성된 값을 그대로 반환하세요. 절대 수정하지 마세요.

{
  "등기부유형": null,

  "물건정보": {
    "지번주소": null,
    "도로명주소": null,
    "건물명": null,
    "건물유형": null,
    "구조": null,
    "총층수": null,
    "해당층": null,
    "호수": null,
    "전용면적_m2": null,
    "건물면적_m2": null,
    "지목": null,
    "토지면적_m2": null,
    "대지권종류": null,
    "대지권비율": null,
    "별도등기여부": false,
    "별도등기비고": null
  },

  "집주인정보": {
    "소유자명": null,
    "주민번호_앞자리": null,
    "소유형태": null,
    "지분": null,
    "취득원인": null,
    "취득일자": null,
    "주소": null,
    "공유자목록": [],
    "매매목록": {
      "목록번호": null,
      "등기목적": null,
      "등기원인": null,
      "부동산개수": null,
      "분석대상포함": null,
      "내역": []
    }
  },

  "보증금관련분쟁이력": {
    "임차권등기명령": {
      "건수": 0,
      "내역": [],
      "말소이력": { "건수": 0, "내역": [] },
      "설명": "임차권등기명령은 임대차 계약이 끝났는데도 집주인이 보증금을 돌려주지 않아 세입자가 법원에 신청한 조치예요. 이 기록이 있으면 집주인이 이전에 보증금을 제때 돌려주지 않은 이력이 있다는 의미예요."
    }
  },

  "집정보": {
    "소유권침해내역": {
      "가압류": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "가압류는 채권자가 집주인의 재산을 미리 묶어두는 법적 조치예요. 집주인이 빚을 갚지 않으면 이 집이 경매에 넘어갈 수 있고, 보증금보다 가압류 채권이 먼저 처리될 수 있어요."
      },
      "압류": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "압류는 세금이나 공과금을 납부하지 않아 국가·지자체가 집주인의 재산을 강제로 처분할 수 있도록 묶어두는 조치예요. 압류된 집은 공매로 넘어갈 수 있어요."
      },
      "가등기": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "가등기는 집을 팔거나 담보로 잡으려 할 때 그 가능성을 미리 알리는 표시예요. 가등기가 있으면 나중에 소유권이 바뀔 수 있어요."
      },
      "환매특약": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "환매특약은 집주인이 일정 기간 안에 집을 다시 살 수 있는 권리예요. 환매특약이 있으면 소유권이 되돌아갈 수 있어요."
      },
      "가처분": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "가처분은 법원이 집주인이 집을 마음대로 팔거나 대출을 받지 못하도록 임시로 막는 조치예요."
      },
      "질권": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "질권은 전세권 위에 설정하는 저당권이에요. 전세권자와 실질적인 채권자가 다를 수 있어요."
      }
    },
    "소유권외권리사항": {
      "근저당권": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "근저당권은 집을 담보로 빌린 대출이에요. 집주인이 대출을 갚지 못하면 이 집이 경매에 넘어갈 수 있고, 근저당 채권이 보증금보다 먼저 배당돼요."
      },
      "신탁등기": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "신탁등기가 걸린 집은 실제 집주인이 아닌 신탁회사가 관리해요. 계약 권한이 누구에게 있는지, 임대가 허용되는지 반드시 확인이 필요해요."
      },
      "전세권": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "전세권은 세입자가 법적 보호를 받으며 집을 안정적으로 거주할 수 있는 권리예요. 선순위 전세권이 있으면 보증금 보호가 약해질 수 있어요."
      },
      "지상권": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "지상권은 다른 사람이 이 토지 위에 건물을 짓거나 사용할 수 있는 권리예요. 지상권이 설정되어 있으면 토지 활용에 제한이 생겨요."
      },
      "구분지상권": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "구분지상권은 지하나 공중의 특정 범위에 대한 이용권이에요. 재건축·개발 시 제한이 될 수 있어요."
      },
      "지역권": {
        "건수": 0,
        "내역": [],
        "말소이력": { "건수": 0, "내역": [] },
        "설명": "지역권은 다른 토지 소유자가 통행·수도 등 목적으로 이 토지를 이용할 수 있는 권리예요."
      }
    },
    "경매공매내역": {
      "건수": 0,
      "내역": [],
      "말소이력": { "건수": 0, "내역": [] },
      "설명": "경매는 집주인이 빚을 갚지 못해 법원이 강제로 집을 파는 절차예요. 공매는 세금 미납으로 국가가 처분하는 절차예요. 경매·공매가 진행 중이면 보증금을 돌려받기 매우 어려울 수 있어요."
    }
  },

  "종합평가": {
    "위험등급": null,
    "계약판단": null,
    "한줄요약": null,
    "설명": null,
    "선순위채권합계": null
  }
}

[내역 항목 구조]
내역/말소이력.내역 배열에 항목을 추가할 때는 아래 필드 구조를 정확히 따르세요.

집주인정보.공유자목록[]:
  { "소유자명": null, "주민번호_앞자리": null, "지분": null, "주소": null }

집주인정보.매매목록.내역[]:
  { "일련번호": null, "소재지": null, "분석대상여부": null }

임차권등기명령.내역[] / 말소이력.내역[]:
  { "등기일자": null, "보증금": null, "임차인": null }

가압류.내역[] / 말소이력.내역[]:
  { "등기일자": null, "청구금액": null, "채권자": null }

압류.내역[] / 말소이력.내역[]:
  { "등기일자": null, "처분청": null }

가등기.내역[] / 말소이력.내역[]:
  { "등기일자": null, "가등기유형": null }

환매특약.내역[] / 말소이력.내역[]:
  { "등기일자": null }

가처분.내역[] / 말소이력.내역[]:
  { "등기일자": null, "신청인": null }

질권.내역[] / 말소이력.내역[]:
  { "등기일자": null, "채권자": null, "채권최고액": null }

근저당권.내역[]:
  {
    "등기일자": null, "채권최고액": null, "채권자": null, "채무자": null,
    "공동담보": {
      "목록번호": null, "권리종류": null, "부동산개수": null, "분析대상포함": null,
      "내역": [{ "일련번호": null, "소재지": null, "분析대상여부": null, "변경소멸": null }]
    }
  }
  ※ 공동담보가 없으면 "공동담보": null

근저당권.말소이력.내역[]:
  { "등기일자": null, "채권최고액": null, "채권자": null }

신탁등기.내역[]:
  { "등기일자": null, "수탁자명": null, "신탁원부번호": null }

신탁등기.말소이력.내역[]:
  { "등기일자": null, "수탁자명": null }

전세권.내역[] / 말소이력.내역[]:
  { "등기일자": null, "전세금액": null, "전세권자": null }

지상권.내역[] / 말소이력.내역[]:
  { "등기일자": null, "지상권자": null }

구분지상권.내역[]:
  { "등기일자": null, "지상권자": null, "범위": null }

구분지상권.말소이력.내역[]:
  { "등기일자": null, "지상권자": null }

지역권.내역[] / 말소이력.내역[]:
  { "등기일자": null, "요역지": null }

경매공매내역.내역[]:
  { "등기일자": null, "경매유형": null, "채권자": null, "법원": null, "사건번호": null }

경매공매내역.말소이력.내역[]:
  { "등기일자": null, "경매유형": null, "채권자": null }
"""

_TYPE_CONTEXT = {
    "집합건물": """[집합건물 유형 안내]
이 등기부는 집합건물(아파트·오피스텔·다세대 등)입니다.

채울 필드:
  - 물건정보: 건물명, 건물유형, 구조, 총층수, 해당층, 호수, 전용면적_m2, 대지권종류, 대지권비율, 별도등기여부
  - 건물면적_m2, 지목, 토지면적_m2 → null

추가 확인 사항 (설명 필드에 반영):
  - 대지권 미등기: 표제부(대지권의 표시) 섹션이 없거나 "대지권 미등기" 표시 시, 토지 사용 권한이
    불확실할 수 있다는 내용을 해당 항목 설명에 포함하세요.
  - 별도등기: "별도등기 있음"이 현재유효 텍스트에 있고, 같은/후속 현재유효 행의 "별도등기말소"로
    해소되지 않은 경우에만 별도등기여부(true)와 함께 별도등기비고에 기재하세요.
    말소된 행이나 말소내용의 "별도등기 있음"은 현재 위험으로 보지 마세요.
  - 보증금관련분쟁이력: 을구의 임차권등기명령에서 추출하세요.""",
    "일반건물": """[일반건물 유형 안내]
이 등기부는 일반건물(단독주택·다가구 등)입니다. 토지는 별도 등기부입니다.

채울 필드:
  - 물건정보: 건물유형, 구조, 총층수, 건물면적_m2
  - 호수, 전용면적_m2, 대지권 관련 필드 → null

추가 확인 사항 (설명 필드에 반영):
  - 토지 등기부 분리: 이 건물의 토지는 별도 등기부입니다. 종합평가.설명에 반드시 토지 등기부
    별도 확인을 안내하세요.
  - 소유자와 임대인 동일 여부: 종합평가.설명에 계약 전 신분증·등기부 대조 안내를 포함하세요.
  - 다가구 선순위 임차인: 건물유형이 다가구 주택으로 판단되면 종합평가.설명에 다른 세입자
    보증금이 등기부에 나오지 않으므로 확정일자 현황 확인을 안내하세요.
  - 보증금관련분쟁이력: 을구의 임차권등기명령에서 추출하세요.""",
    "토지": """[토지 유형 안내]
이 등기부는 토지 단독 등기부입니다.

채울 필드:
  - 물건정보: 지번주소, 지목, 토지면적_m2
  - 건물 관련 필드(건물명/건물유형/구조/층수/호수/전용면적/건물면적/대지권) → null
  - 보증금관련분쟁이력 → 건수 0, 내역 [], 설명 null (토지는 임대차 대상이 아님)

핵심 확인 항목:
  지상권, 구분지상권, 지역권이 토지 등기부의 핵심 위험 요소입니다.
  이 세 항목은 없어도 안심 설명과 함께 반드시 설명 필드를 채우세요.""",
    "미확정": """[유형 미확정 안내]
OCR 섹션명에서 표제부를 인식하지 못했습니다. 원본 문서를 확인하세요.
파악 가능한 정보만 채우고, 나머지는 null 또는 빈 배열로 반환하세요.
등기부유형은 "미확정"으로 반환하세요.""",
}


# ────────────────────────────────────────────────────────────────
# 프롬프트 구성
# ────────────────────────────────────────────────────────────────


def _build_messages(ocr_json: dict, registry_type: str) -> list[dict]:
    """
    Input:
        ocr_json (dict): 압축된 OCR JSON
        registry_type (str): 압축 전 원본 JSON으로 판별한 등기부 유형

    Output:
        list[dict]: OpenAI chat.completions API에 전달할 messages 배열

    Description:
        - developer 메시지에 섹션 설명, 출력 스키마, 판단 기준을 포함합니다.
        - user 메시지에 압축된 OCR JSON을 포함합니다.
    """
    type_context = _TYPE_CONTEXT[registry_type]

    developer_prompt = f"""당신은 등기부등본 OCR 결과를 구조화하고 위험 신호를 요약하는 분석기입니다.
법률 자문을 제공하지 않으며, 분석 결과는 참고용입니다.

=== 등기부 유형 ==={type_context}

=== 입력 JSON 구조 ===
- sections: 등기부등본 섹션 목록
  - section.name: 섹션명
  - rows[].row_index: 원본 OCR 행 번호. rows 배열 순서와 row_index는 등기부의 위에서 아래 순서를
    나타내며, 후속 행이 이전 행의 권리를 말소·변경할 수 있습니다.
  - rows[].row_status: 행 전체의 말소 상태를 나타냅니다.
      - "active"  : 이 행 전체가 현재 유효함
      - "canceled": 이 행 전체가 말소됨
      - "partial" : 이 행의 일부 셀은 유효하고 일부는 말소됨 (셀마다 상태가 다를 수 있음)
  - rows[].data[컬럼명]: 셀값은 항상 아래 키를 가진 객체입니다.
      - row_status가 "active"인 행  → {{"현재유효": "현재 살아있는 내용"}}
      - row_status가 "canceled"인 행 → {{"말소내용": "말소된 내용"}}
      - row_status가 "partial"인 행  → 셀마다 독립적으로 판단. 해당 셀에 유효한 내용과 말소된 내용이 모두 있으면 {{"현재유효": "...", "말소내용": "..."}}, 한쪽만 OCR에서 인식된 경우 해당 키만 존재

=== 섹션별 역할 ==={_SECTION_DESCRIPTION}
=== 출력 형식 ==={_SCHEMA_UNIFIED}
=== 판단 기준 ==={_JUDGMENT_CRITERIA}"""

    user_prompt = f"""다음 등기부등본 OCR 결과를 분석하여 지정된 JSON 구조로 반환하세요.

{json.dumps(ocr_json, ensure_ascii=False, indent=2)}"""

    return [
        {"role": "developer", "content": developer_prompt},
        {"role": "user", "content": user_prompt},
    ]


# ────────────────────────────────────────────────────────────────
# 서비스
# ────────────────────────────────────────────────────────────────


async def analyze_registry_with_llm(
    db: AsyncSession,
    redis: Redis,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    reissue_task_id: uuid.UUID | None = None,
    source_status_id: uuid.UUID | None = None,
) -> LLMReportData:
    """
    Input:
        db (AsyncSession): 비동기 데이터베이스 세션
        redis (Redis): 비동기 Redis 클라이언트 (유저 rate limit 관리)
        nest_id (uuid.UUID): 분석 대상 둥지 ID
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        LLMReportData: 생성된 LLM 분석 보고서 데이터

    Exception:
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        FileNotFoundException(404): 해당 둥지의 등기부등본 파일이 없는 경우
        OcrNotReadyException(400): OCR 결과(ocr_text)가 아직 없는 경우
        LLMCooldownException(429): 같은 둥지의 동일 문서 유형에 대해 5분 안에 3회를 초과해 재요청한 경우
        LLMUserRateLimitException(429): 유저의 1시간 요청 횟수(10회)를 초과한 경우
        LLMRateLimitException(429): OpenAI API rate limit 초과 시
        LLMAPIException(500): OpenAI API 호출 실패 시
        LLMResponseParseException(500): LLM 응답 JSON 파싱 실패 시

    Description:
        - 둥지 소유 권한을 검증합니다.
        - 해당 둥지의 REGISTRY 타입 파일을 조회하고 ocr_text 유무를 확인합니다.
        - OCR 준비가 확인된 뒤 유저당 1시간 10회 rate limit을 먼저 검사합니다. (Redis)
        - rate limit 통과 후 같은 둥지 5분 윈도우 3회 쿨다운을 적용합니다. (Redis)
        - OCR JSON을 압축하여 LLM 호출 토큰을 절감합니다.
        - 등기부 유형을 판별하여 유형별 프롬프트를 구성합니다.
        - OpenAI API로 분석을 요청합니다.
        - LLMReport 레코드를 생성하고 저장합니다.
        - LLM 호출 단계 실패(RateLimitError/APIError)는 best-effort로 cooldown·rate를 되돌립니다.
        - 응답 parse(LLMResponseParseException) 및 DB 저장 단계 실패는 quota를 보존합니다 (LLM 호출 비용이 이미 발생).
    """
    nest = await db.get(Nest, nest_id)
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    reissue_task: IssuanceTask | None = None
    if reissue_task_id is not None:
        reissue_task = await _get_reissue_task_for_analysis(
            db,
            nest_id=nest_id,
            reissue_task_id=reissue_task_id,
        )
        file = await db.get(File, reissue_task.file_id)
    else:
        file_result = await db.execute(
            select(File)
            .where(
                File.nest_id == nest_id,
                File.document_type == DocumentTypeEnum.REGISTRY,
            )
            .order_by(File.created_at.desc())
            .limit(1)
        )
        file = file_result.scalar_one_or_none()
    if not file:
        raise FileNotFoundException("등기부등본 파일을 찾을 수 없습니다.")
    if file.nest_id != nest_id or file.document_type != DocumentTypeEnum.REGISTRY:
        raise RegistryReissueNotReadyException()
    if not file.ocr_text:
        raise OcrNotReadyException()

    # OCR 준비 여부가 확인된 뒤에만 제한을 소모한다.
    # 준비 전 방어 요청이 실제 LLM 호출 없이 cooldown/quota를 태우지 않도록 한다.
    # 또한 rate 검사를 cooldown SET보다 먼저 수행해, quota 초과 사용자가
    # 호출도 못 한 채 nest의 cooldown을 5분간 잠그는 비대칭을 막는다.
    rate_key = f"llm:rate:user:{user_id}"
    current = await redis.get(rate_key)
    if current is not None and int(current) >= 10:
        raise LLMUserRateLimitException()

    # 둥지 단위로 5분에 3회까지 허용한다. 첫 INCR에만 EXPIRE를 걸어 슬라이딩이 아닌
    # 5분 단위 윈도우로 동작시키고, 4회째부터 LLMCooldownException으로 막는다.
    #
    # 3회로 정한 이유 — 두 가지 위험 사이의 중간값:
    #   1) 너무 빡빡하면(예: 1회): JSON 파싱·DB 저장 등 LLM 호출 이후 단계에서
    #      예기치 않은 오류가 나면 사용자는 결과를 못 받는데도 쿨다운에 5분간 묶여
    #      재시도조차 못 하는 비대칭이 발생한다.
    #   2) 너무 느슨하면: 같은 둥지에 대한 악의적·실수성 연속 호출로 OpenAI 비용이
    #      그대로 누적된다.
    # 사용자 입장에서 "한두 번 실패해도 곧바로 다시 시도"는 가능하면서, 의도적인
    # 연속 호출 abuse는 5분 단위로 차단되도록 3회를 선택했다.
    cooldown_key = f"llm:cooldown:nest:{nest_id}:registry"
    cooldown_count = await redis.incr(cooldown_key)
    if cooldown_count == 1:
        await redis.expire(cooldown_key, 300)
    if cooldown_count > 3:
        raise LLMCooldownException()

    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)

    settings = get_settings()
    client = get_llm_client()
    compressed = _compress_ocr_json(file.ocr_text)
    # 섹션명은 압축 후 유실되므로 원본 기준으로 유형 판별
    registry_type = _detect_registry_type(file.ocr_text)
    messages = _build_messages(compressed, registry_type)

    try:
        response = await client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=messages,
            response_format={"type": "json_object"},
        )
    except openai.RateLimitError as e:
        logger.warning("LLM rate limit exceeded: %s", e)
        send_discord_alert(
            title="OpenAI API quota 초과",
            description=f"OpenAI API 호출 중 `RateLimitError`가 발생했습니다. 크레딧을 확인하십시오.\n\n**에러 내용:** {e}",
            level="critical",
        )
        await _rollback_llm_limit(
            redis,
            rate_key=rate_key,
            cooldown_key=cooldown_key,
        )
        raise LLMRateLimitException()
    except openai.APIError as e:
        logger.error("LLM API error: %s", e)
        await _rollback_llm_limit(
            redis,
            rate_key=rate_key,
            cooldown_key=cooldown_key,
        )
        raise LLMAPIException()

    try:
        output_report = json.loads(response.choices[0].message.content or "{}")
    except json.JSONDecodeError as e:
        logger.error("LLM response parse error: %s", e)
        raise LLMResponseParseException()
    corrected = _apply_registry_state_overrides(output_report, compressed)
    if corrected:
        await _regenerate_summary_narrative(output_report, client, settings.LLM_MODEL)
    summary: dict[str, Any] | None = output_report.get("종합평가") or None

    report = LLMReport(
        nest_id=nest_id,
        file_id=file.id,
        output_report=output_report,
        summary=summary,
        ai_model=response.model,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)

    logger.info(
        "LLM report created: report_id=%s, nest_id=%s, file_id=%s",
        report.id,
        nest_id,
        file.id,
    )

    report_data = LLMReportData(
        id=report.id,
        nest_id=report.nest_id,
        file_id=report.file_id,
        output_report=report.output_report,
        summary=report.summary,
        ai_model=report.ai_model,
        created_at=report.created_at,
    )

    if reissue_task is not None:
        await _mark_reissue_reanalysis_success(
            db,
            nest_id=nest_id,
            user_id=user_id,
            reissue_task=reissue_task,
        )
    elif source_status_id is not None:
        await _mark_registry_analysis_success(
            db,
            nest_id=nest_id,
            user_id=user_id,
            source_status_id=source_status_id,
        )

    return report_data
