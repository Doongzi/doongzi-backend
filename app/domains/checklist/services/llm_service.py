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
import uuid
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
)
from app.domains.checklist.llm.client import get_llm_client
from app.domains.checklist.schemas import LLMReportData
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File, LLMReport
from app.models.enums import DocumentTypeEnum
from app.models.nest import Nest

logger = logging.getLogger("checklist.llm.service")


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

        for row in section.get("rows", []):
            row_status = row.get("row_status", "active")
            compressed_data = {}

            for col_name, cell in row.get("data", {}).items():
                value = _compress_cell(cell, row_status)
                if value is not None:
                    compressed_data[col_name] = value

            if compressed_data:
                compressed_rows.append(
                    {"row_status": row_status, "data": compressed_data}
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
# 등기부 유형 판별
# ────────────────────────────────────────────────────────────────


def _detect_registry_type(ocr_json: dict) -> str:
    """
    Input:
        ocr_json (dict): 압축된 OCR JSON. sections[].section.name 필드를 참조함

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
      - 등기원인 및 기타사항에 "별도등기 있음" → 토지 등기부에 별도 권리관계가 있다는 신호. 토지 등기부 별도 확인 필요 (담보·제한 내용은 토지 등기부에서만 확인 가능)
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
      - 근저당권설정 → 채권최고액, 채무자, 근저당권자, 공동담보목록번호 파싱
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
  • 동일 근저당에 묶인 여러 부동산 목록
  • row_status "partial": 일련번호 말소 + 변경소멸 이력 존재
      - 변경소멸에 "임의경매로 인한 매각" → 해당 물건 경매 매각됨
      - 다른 물건 매각 시 남은 물건의 담보 부담 증가

[매매목록]
  • 공유지분 매매 시 거래 대상 부동산 목록과 거래가액
  • 이 섹션이 존재하면 공유지분 거래임을 의미
"""

_JUDGMENT_CRITERIA = """
※ 이 분석은 OCR 결과를 구조화하고 위험 신호를 요약하는 참고용입니다. 법률 자문이 아니며, 권리의 우선순위·보증금 회수 가능성은 전문가 검토가 필요할 수 있습니다.

[생성 순서]
물건정보·소유권현황·권리부담을 먼저 추출한 뒤, 그 결과를 바탕으로 재무위험을 계산하고, 위험도를 판단하고, 마지막으로 사용자안내를 작성하세요.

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

체크리스트 상태 기준:
  - "위험": 즉각 계약을 재고해야 하는 항목
  - "주의": 확인 후 판단이 필요한 항목
  - "확인필요": 등기부 외 서류에서 확인해야 하는 항목
  - "정보": 계약 조건에 영향을 주는 참고 정보

사용자안내.설명 작성 기준:
  - 부동산 지식이 없는 사회초년생도 이해할 수 있는 쉬운 말로 2~3문장 서술하세요.
  - 발견된 위험 요소와 그 의미, 계약 시 주의할 점을 포함하세요.
  - 전문 용어는 괄호로 풀어서 설명하세요. 예: "근저당(집을 담보로 빌린 돈)"

출력 규칙:
  - 입력 OCR에 명시적으로 존재하지 않는 값은 추정하지 말고 null로 반환하세요.
  - 없는 항목은 빈 배열([]) 또는 null로 채우고 생략하지 마세요.
  - 말소(canceled)된 항목은 위험도 계산에 포함하지 마세요. 사용자안내.주의사항에 필요한 경우에만 서술하세요.
  - 반드시 순수 JSON만 반환하세요. 마크다운 코드블록·설명 텍스트 없이 JSON만 출력하세요.
"""

_SCHEMA_AGGREGATE = """
이 등기부는 집합건물(아파트·오피스텔·다세대 등)입니다.
아래 JSON 구조로 반환하세요. 날짜는 "YYYY-MM-DD", 금액은 원화 정수. OCR에 없는 값은 null.

{
  "등기부유형": "집합건물",
  "물건정보": {
    "주소": { "지번주소": null, "도로명주소": null, "호수": null, "표시주소": null },
    "건물": { "건물명": null, "건물유형": null, "총세대수": null, "총층수": null, "해당층": null, "구조": null, "전용면적_m2": null },
    "토지": { "지목": null, "면적_m2": null, "대지권종류": null, "대지권비율": null, "별도등기여부": false, "별도등기비고": null }
  },
  "소유권현황": {
    "현재소유자": { "소유자명": null, "소유형태": null, "취득원인": null, "취득일자": null, "소유자수": null, "공유자목록": [] },
    "토지소유자명": null,
    "건물토지소유자일치": null,
    "신탁등기": { "신탁여부": false, "수탁자명": null, "위탁자명": null, "신탁원부번호": null, "임대권한주의": false },
    "가등기": { "소유권이전청구권가등기": false, "담보가등기": false, "가등기비고": null },
    "환매특약": false,
    "임대권한문제가능성": false,
    "임대권한비고": null,
    "특수등기목록": []
  },
  "권리부담": {
    "근저당목록": [{ "순위": null, "채권최고액": null, "채무자": null, "채권자": null, "등기일자": null, "공동담보목록번호": null, "설명": null }],
    "전세권목록": [{ "순위": null, "전세금액": null, "전세권자": null, "등기일자": null, "설명": null }],
    "가압류목록": [{ "순위": null, "채권자": null, "청구금액": null, "사건번호": null, "등기일자": null, "설명": null }],
    "가처분목록": [{ "순위": null, "신청인": null, "등기일자": null, "설명": null }],
    "경매목록": [{ "순위": null, "경매유형": null, "채권자": null, "법원": null, "사건번호": null, "등기일자": null, "설명": null }],
    "압류목록": [{ "순위": null, "처분청": null, "등기일자": null, "설명": null }],
    "임차권등기목록": [{ "순위": null, "임차인": null, "보증금": null, "확정일자": null, "점유개시일": null, "등기일자": null, "사건번호": null, "설명": null }],
    "지상권목록": [{ "순위": null, "지상권자": null, "등기일자": null, "설명": null }],
    "공매공고여부": false,
    "전세권위저당권목록": [{ "순위": null, "채권자": null, "채권최고액": null, "등기일자": null, "설명": null }],
    "공동담보": { "공동담보여부": false, "연관물건목록": [{ "표시": null, "상태": null, "매각일자": null }], "설명": null }
  },
  "재무위험": {
    "선순위근저당합계": null, "선순위전세권합계": null, "선순위임차권보증금합계": null, "선순위채권추정총합계": null,
    "항목별내역": { "근저당": null, "전세권": null, "가압류청구금액": null, "임차권등기보증금": null },
    "재무위험설명": null
  },
  "위험도": {
    "위험등급": null,
    "위험점수": null,
    "위험항목": {
      "경매진행": false, "가압류": false, "가처분": false, "압류": false,
      "임차권등기": false, "선순위근저당존재": false, "신탁등기": false,
      "가등기": false, "환매특약": false, "토지별도등기": false, "민간임대주택등기": false
    }
  },
  "사용자안내": {
    "계약판단": null,
    "한줄요약": null,
    "설명": null,
    "체크리스트": [{ "항목": null, "상태": null, "상세": null }],
    "주의사항": [{ "분류": null, "위험등급": null, "내용": null }]
  }
}
"""

_SCHEMA_GENERAL = """
이 등기부는 일반건물(단독주택·다가구 등)입니다.
토지는 별도 등기부로 분리되어 있습니다.
아래 JSON 구조로 반환하세요. 날짜는 "YYYY-MM-DD", 금액은 원화 정수. OCR에 없는 값은 null.

{
  "등기부유형": "일반건물",
  "물건정보": {
    "주소": { "지번주소": null, "도로명주소": null, "표시주소": null },
    "건물": { "건물유형": null, "총층수": null, "구조": null, "건물면적_m2": null },
    "토지": { "별도등기부안내": "일반건물은 토지가 별도 등기부입니다. 토지 등기부를 반드시 추가로 확인하세요.", "지번주소": null }
  },
  "소유권현황": {
    "현재소유자": { "소유자명": null, "소유형태": null, "취득원인": null, "취득일자": null, "소유자수": null, "공유자목록": [] },
    "신탁등기": { "신탁여부": false, "수탁자명": null, "위탁자명": null, "신탁원부번호": null, "임대권한주의": false },
    "가등기": { "소유권이전청구권가등기": false, "담보가등기": false, "가등기비고": null },
    "환매특약": false,
    "임대권한문제가능성": false,
    "임대권한비고": null,
    "특수등기목록": []
  },
  "권리부담": {
    "근저당목록": [{ "순위": null, "채권최고액": null, "채무자": null, "채권자": null, "등기일자": null, "공동담보목록번호": null, "설명": null }],
    "전세권목록": [{ "순위": null, "전세금액": null, "전세권자": null, "등기일자": null, "설명": null }],
    "가압류목록": [{ "순위": null, "채권자": null, "청구금액": null, "사건번호": null, "등기일자": null, "설명": null }],
    "가처분목록": [{ "순위": null, "신청인": null, "등기일자": null, "설명": null }],
    "경매목록": [{ "순위": null, "경매유형": null, "채권자": null, "법원": null, "사건번호": null, "등기일자": null, "설명": null }],
    "압류목록": [{ "순위": null, "처분청": null, "등기일자": null, "설명": null }],
    "임차권등기목록": [{ "순위": null, "임차인": null, "보증금": null, "확정일자": null, "점유개시일": null, "등기일자": null, "사건번호": null, "설명": null }],
    "지상권목록": [{ "순위": null, "지상권자": null, "등기일자": null, "설명": null }],
    "공매공고여부": false,
    "전세권위저당권목록": [{ "순위": null, "채권자": null, "채권최고액": null, "등기일자": null, "설명": null }],
    "공동담보": { "공동담보여부": false, "연관물건목록": [{ "표시": null, "상태": null, "매각일자": null }], "설명": null }
  },
  "재무위험": {
    "선순위근저당합계": null, "선순위전세권합계": null, "선순위임차권보증금합계": null, "선순위채권추정총합계": null,
    "항목별내역": { "근저당": null, "전세권": null, "가압류청구금액": null, "임차권등기보증금": null },
    "재무위험설명": null
  },
  "위험도": {
    "위험등급": null,
    "위험점수": null,
    "위험항목": {
      "경매진행": false, "가압류": false, "가처분": false, "압류": false,
      "임차권등기": false, "선순위근저당존재": false, "신탁등기": false,
      "가등기": false, "환매특약": false, "토지별도등기부미확인": true
    }
  },
  "사용자안내": {
    "계약판단": null,
    "한줄요약": null,
    "설명": null,
    "체크리스트": [
      { "항목": "토지 등기부 확인", "상태": "확인필요", "상세": "이 건물의 토지 등기부를 별도로 발급받아 근저당·압류 여부를 확인하세요." },
      { "항목": "소유자와 임대인 동일 여부", "상태": "확인필요", "상세": null }
    ],
    "주의사항": [{ "분류": null, "위험등급": null, "내용": null }]
  }
}
"""

_SCHEMA_LAND = """
이 등기부는 토지 단독 등기부입니다.
아래 JSON 구조로 반환하세요. 날짜는 "YYYY-MM-DD", 금액은 원화 정수. OCR에 없는 값은 null.

{
  "등기부유형": "토지",
  "물건정보": {
    "주소": { "지번주소": null, "표시주소": null },
    "토지": { "지목": null, "면적_m2": null }
  },
  "소유권현황": {
    "현재소유자": { "소유자명": null, "소유형태": null, "취득원인": null, "취득일자": null, "소유자수": null, "공유자목록": [] },
    "신탁등기": { "신탁여부": false, "수탁자명": null, "위탁자명": null, "신탁원부번호": null, "임대권한주의": false },
    "가등기": { "소유권이전청구권가등기": false, "담보가등기": false, "가등기비고": null },
    "환매특약": false,
    "특수등기목록": []
  },
  "권리부담": {
    "근저당목록": [{ "순위": null, "채권최고액": null, "채무자": null, "채권자": null, "등기일자": null, "공동담보목록번호": null, "설명": null }],
    "전세권목록": [{ "순위": null, "전세금액": null, "전세권자": null, "등기일자": null, "설명": null }],
    "가압류목록": [{ "순위": null, "채권자": null, "청구금액": null, "사건번호": null, "등기일자": null, "설명": null }],
    "가처분목록": [{ "순위": null, "신청인": null, "등기일자": null, "설명": null }],
    "경매목록": [{ "순위": null, "경매유형": null, "채권자": null, "법원": null, "사건번호": null, "등기일자": null, "설명": null }],
    "압류목록": [{ "순위": null, "처분청": null, "등기일자": null, "설명": null }],
    "지상권목록": [{ "순위": null, "지상권자": null, "등기일자": null, "설명": null }],
    "지역권목록": [{ "순위": null, "요역지": null, "등기일자": null, "설명": null }],
    "구분지상권목록": [{ "순위": null, "지상권자": null, "범위": null, "등기일자": null, "설명": null }],
    "공매공고여부": false,
    "공동담보": { "공동담보여부": false, "연관물건목록": [{ "표시": null, "상태": null, "매각일자": null }], "설명": null }
  },
  "재무위험": {
    "선순위근저당합계": null, "선순위채권추정총합계": null,
    "항목별내역": { "근저당": null, "전세권": null, "가압류청구금액": null },
    "재무위험설명": null
  },
  "위험도": {
    "위험등급": null,
    "위험점수": null,
    "위험항목": {
      "경매진행": false, "가압류": false, "가처분": false, "압류": false,
      "선순위근저당존재": false, "신탁등기": false, "가등기": false, "환매특약": false
    }
  },
  "사용자안내": {
    "계약판단": null,
    "한줄요약": null,
    "설명": null,
    "체크리스트": [{ "항목": null, "상태": null, "상세": null }],
    "주의사항": [{ "분류": null, "위험등급": null, "내용": null }]
  }
}
"""

_SCHEMA_UNKNOWN = """
등기부 유형을 판별할 수 없습니다. (OCR 섹션명 인식 실패 가능성)
아래 최소 공통 구조로 반환하되, 확인 불가 필드는 null로 채우세요.

{
  "등기부유형": "미확정",
  "유형판별실패사유": "OCR 섹션명에서 표제부를 인식하지 못했습니다. 원본 문서를 확인하세요.",
  "물건정보": { "주소": { "지번주소": null, "도로명주소": null, "표시주소": null } },
  "소유권현황": {
    "현재소유자": { "소유자명": null, "소유형태": null, "취득원인": null, "취득일자": null, "소유자수": null, "공유자목록": [] },
    "신탁등기": { "신탁여부": false, "수탁자명": null, "위탁자명": null, "신탁원부번호": null, "임대권한주의": false },
    "가등기": { "소유권이전청구권가등기": false, "담보가등기": false, "가등기비고": null },
    "환매특약": false, "특수등기목록": []
  },
  "권리부담": { "근저당목록": [], "가압류목록": [], "가처분목록": [], "경매목록": [], "압류목록": [], "임차권등기목록": [] },
  "재무위험": { "선순위채권추정총합계": null, "재무위험설명": null },
  "위험도": { "위험등급": null, "위험점수": null, "위험항목": {} },
  "사용자안내": {
    "계약판단": null,
    "한줄요약": "등기부 유형을 확인할 수 없어 분석이 제한됩니다.",
    "설명": null,
    "체크리스트": [{ "항목": null, "상태": null, "상세": null }],
    "주의사항": [{ "분류": null, "위험등급": null, "내용": null }]
  }
}
"""

_SCHEMA_MAP = {
    "집합건물": _SCHEMA_AGGREGATE,
    "일반건물": _SCHEMA_GENERAL,
    "토지": _SCHEMA_LAND,
    "미확정": _SCHEMA_UNKNOWN,
}


# ────────────────────────────────────────────────────────────────
# 프롬프트 구성
# ────────────────────────────────────────────────────────────────


def _build_messages(ocr_json: dict) -> list[dict]:
    """
    Input:
        ocr_json (dict): 압축된 OCR JSON

    Output:
        list[dict]: OpenAI chat.completions API에 전달할 messages 배열

    Description:
        - 등기부 유형을 판별하여 유형별 출력 스키마를 선택합니다.
        - developer 메시지에 섹션 설명, 출력 스키마, 판단 기준을 포함합니다.
        - user 메시지에 압축된 OCR JSON을 포함합니다.
    """
    registry_type = _detect_registry_type(ocr_json)
    output_schema = _SCHEMA_MAP[registry_type]

    developer_prompt = f"""당신은 등기부등본 OCR 결과를 구조화하고 위험 신호를 요약하는 분석기입니다.
법률 자문을 제공하지 않으며, 분석 결과는 참고용입니다.
이 등기부는 [{registry_type}] 유형입니다.

=== 입력 JSON 구조 ===
- sections: 등기부등본 섹션 목록
  - section.name: 섹션명
  - rows[].row_status: 행 전체의 말소 상태를 나타냅니다.
      - "active"  : 이 행 전체가 현재 유효함
      - "canceled": 이 행 전체가 말소됨
      - "partial" : 이 행의 일부 셀은 유효하고 일부는 말소됨 (셀마다 상태가 다를 수 있음)
  - rows[].data[컬럼명]: 셀값은 항상 아래 키를 가진 객체입니다.
      - row_status가 "active"인 행  → {{"현재유효": "현재 살아있는 내용"}}
      - row_status가 "canceled"인 행 → {{"말소내용": "말소된 내용"}}
      - row_status가 "partial"인 행  → 셀마다 독립적으로 판단. 해당 셀에 유효한 내용과 말소된 내용이 모두 있으면 {{"현재유효": "...", "말소내용": "..."}}, 한쪽만 OCR에서 인식된 경우 해당 키만 존재

=== 섹션별 역할 ==={_SECTION_DESCRIPTION}
=== 출력 형식 ==={output_schema}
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
    messages = _build_messages(compressed)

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
    summary: dict[str, Any] | None = output_report.get("사용자안내") or None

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

    return LLMReportData(
        id=report.id,
        nest_id=report.nest_id,
        file_id=report.file_id,
        output_report=report.output_report,
        summary=report.summary,
        ai_model=report.ai_model,
        created_at=report.created_at,
    )
