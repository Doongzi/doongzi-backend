"""건축물대장 API → 주택유형 판별 E2E 전수 테스트.

다양한 실제 주소를 건축물대장 API에 호출하여 주택유형(PropertyTypeEnum)이
올바르게 결정되는지 검증한다. 비주거용 주소는 OTHERS로 분류되어야 한다.

실행 방법:
    uv run pytest tests/domains/nest/test_building_ledger_e2e.py -v -s -m integration
    uv run python tests/domains/nest/test_building_ledger_e2e.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트 설정 + 환경변수 로드
# ────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# app 모듈 임포트 전에 .env.local 로드 (celery_app.py가 모듈 로드 시점에 get_settings() 호출)
from dotenv import load_dotenv  # noqa: E402

for _env in [PROJECT_ROOT / ".env.local", PROJECT_ROOT / ".env.dev"]:
    if _env.exists():
        load_dotenv(_env, override=False)

from app.domains.nest.utils.building_ledger import (  # noqa: E402
    fetch_and_resolve_property_type,
)
from app.models.enums import PropertyTypeEnum  # noqa: E402

# ────────────────────────────────────────────
# API 키 로드
# ────────────────────────────────────────────


def _load_api_keys() -> tuple[str, str]:
    """환경 변수 또는 .env.local에서 JUSO_API_KEY, BUILDING_REGISTER_SERVICE_KEY 로드.

    Output:
        tuple[str, str]: (juso_api_key, building_register_service_key)
    """
    juso_key = os.environ.get("JUSO_API_KEY", "")
    building_key = os.environ.get("BUILDING_REGISTER_SERVICE_KEY", "")

    env_paths = [
        PROJECT_ROOT / ".env.local",
        PROJECT_ROOT / ".env.dev",
    ]

    for env_path in env_paths:
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("JUSO_API_KEY=") and not juso_key:
                    juso_key = line.split("=", 1)[1].strip()
                if (
                    line.startswith("BUILDING_REGISTER_SERVICE_KEY=")
                    and not building_key
                ):
                    building_key = line.split("=", 1)[1].strip()

    if not juso_key:
        pytest.skip("JUSO_API_KEY not found")
    if not building_key:
        pytest.skip("BUILDING_REGISTER_SERVICE_KEY not found")

    return juso_key, building_key


# ────────────────────────────────────────────
# 테스트 데이터
# ────────────────────────────────────────────


@dataclass
class AddressCase:
    """테스트 케이스 정의.

    Fields:
        address: 도로명 주소
        expected: 예상 PropertyTypeEnum (None이면 타입 체크 생략, 성공만 확인)
        floor_no: 층 번호 (오피스텔 판별 보조)
        address_detail: 상세 주소 (동/호 파싱용, 전유부 API 확인에 사용)
        label: 테스트 라벨
    """

    address: str
    expected: PropertyTypeEnum | None = None
    floor_no: int | None = None
    address_detail: str | None = None
    label: str = ""


# CSV에서 추출한 등본 발급 주소 (주거용)
# expected는 실제 건축물대장 API 응답 기준 (2026-03-22 검증)
RESIDENTIAL_ADDRESSES: list[AddressCase] = [
    # ── 공동주택 (아파트) ──
    AddressCase(
        address="서울특별시 관악구 남현동 602-182",
        expected=PropertyTypeEnum.APARTMENT,
        label="한울아파트 (아파트)",
    ),
    # ── 공동주택 (연립다세대/빌라) ──
    AddressCase(
        address="서울특별시 은평구 연서로13길 25",
        expected=PropertyTypeEnum.VILLA,
        label="은평구 연서로 (다세대)",
    ),
    AddressCase(
        address="서울특별시 은평구 연서로40길 5-8",
        expected=PropertyTypeEnum.VILLA,
        label="은평구 연서로40길 (다세대)",
    ),
    AddressCase(
        address="서울특별시 은평구 진흥로 57-5",
        expected=PropertyTypeEnum.VILLA,
        address_detail="502호",
        label="은평구 진흥로 (복합/전유부→다세대호수)",
    ),
    AddressCase(
        address="서울특별시 은평구 진흥로 57-5",
        expected=PropertyTypeEnum.OFFICETEL,
        address_detail="301호",
        label="은평구 진흥로 (복합/전유부→오피스텔호수)",
    ),
    AddressCase(
        address="서울특별시 성북구 정릉동 206-110",
        expected=PropertyTypeEnum.VILLA,
        label="반석드림빌 (다세대)",
    ),
    AddressCase(
        address="서울특별시 도봉구 도봉동 634-6",
        expected=PropertyTypeEnum.VILLA,
        address_detail="503호",
        label="다이아포레 (복합/전유부→다세대호수)",
    ),
    AddressCase(
        address="서울특별시 도봉구 도봉동 634-6",
        expected=PropertyTypeEnum.OFFICETEL,
        address_detail="204호",
        label="다이아포레 (복합/전유부→오피스텔호수)",
    ),
    AddressCase(
        address="서울특별시 은평구 불광동 331-148",
        expected=PropertyTypeEnum.VILLA,
        label="불광동 (다세대)",
    ),
    AddressCase(
        address="서울특별시 은평구 역촌동 83-50",
        expected=PropertyTypeEnum.VILLA,
        label="역촌동 (다세대)",
    ),
    # ── 오피스텔 ──
    AddressCase(
        address="서울특별시 종로구 난계로 257",
        expected=PropertyTypeEnum.OFFICETEL,
        label="숭인한성아펠시티 (업무시설/오피스텔)",
    ),
    AddressCase(
        address="서울특별시 종로구 지봉로 37-29",
        expected=PropertyTypeEnum.OFFICETEL,
        floor_no=9,
        label="종로구 지봉로 오피스텔",
    ),
    # ── 공동주택 + 복합용도 (etcPurps에 오피스텔 포함되지만 mainPurps=공동주택) ──
    AddressCase(
        address="서울특별시 중구 황학동 1572",
        expected=PropertyTypeEnum.APARTMENT,
        address_detail="1402호",
        label="동광팰리스 (복합/전유부→아파트호수)",
    ),
    AddressCase(
        address="서울특별시 중구 황학동 1572",
        expected=PropertyTypeEnum.OFFICETEL,
        address_detail="403호",
        label="동광팰리스 (복합/전유부→오피스텔호수)",
    ),
    AddressCase(
        address="서울특별시 종로구 숭인동 296-19",
        expected=PropertyTypeEnum.APARTMENT,
        label="삼전솔하임2차 (공동주택/5층이상)",
    ),
    AddressCase(
        address="서울특별시 중구 동호로33길 15",
        expected=PropertyTypeEnum.APARTMENT,
        address_detail="1218호",
        label="중구 동호로 (복합/전유부→아파트호수)",
    ),
    AddressCase(
        address="서울특별시 중구 동호로33길 15",
        expected=PropertyTypeEnum.OFFICETEL,
        address_detail="316호",
        label="중구 동호로 (복합/전유부→오피스텔호수)",
    ),
    AddressCase(
        address="서울특별시 종로구 성균관로7길 37",
        expected=PropertyTypeEnum.APARTMENT,
        label="종로구 성균관로 (공동주택/5층이상)",
    ),
    AddressCase(
        address="서울특별시 금천구 디지털로12길 15",
        expected=PropertyTypeEnum.APARTMENT,
        address_detail="1027호",
        label="금천구 디지털로 (복합/전유부→아파트호수)",
    ),
    AddressCase(
        address="서울특별시 금천구 디지털로12길 15",
        expected=PropertyTypeEnum.OFFICETEL,
        address_detail="302호",
        label="금천구 디지털로 (복합/전유부→오피스텔호수)",
    ),
    AddressCase(
        address="서울특별시 영등포구 국회대로53길 24-12",
        expected=PropertyTypeEnum.VILLA,
        label="영등포구 국회대로 (공동주택/도시형생활주택+업무시설)",
    ),
    AddressCase(
        address="서울특별시 노원구 동일로 1009-9",
        expected=PropertyTypeEnum.VILLA,
        label="노원구 동일로 (공동주택/다세대도시형생활주택)",
    ),
    # ── 업무시설 + 집합 (etcPurps에 "오피스텔" 없지만 층별개요에서 확인됨) ──
    AddressCase(
        address="서울특별시 중구 퇴계로73가길 18",
        expected=PropertyTypeEnum.OFFICETEL,
        label="중구 퇴계로 (업무시설/층별개요 오피스텔)",
    ),
    # ── 단독주택 ──
    AddressCase(
        address="서울특별시 마포구 합정동 398-20",
        expected=PropertyTypeEnum.MULTI_FAMILY,
        label="합정동 (단독주택/다가구용)",
    ),
    # ── 공동주택이지만 CSV에서 다가구로 분류된 것들 ──
    AddressCase(
        address="서울특별시 동작구 상도동 301-101",
        expected=PropertyTypeEnum.APARTMENT,
        label="시나빌 (공동주택/5층이상)",
    ),
]

# 추가 검증 주소 — 유형별 커버리지 보강 (2026-03-22 API 응답 기준 확정)
ADDITIONAL_ADDRESSES: list[AddressCase] = [
    # ── 대단지 아파트 ──
    AddressCase(
        address="서울특별시 송파구 올림픽로 99",
        expected=PropertyTypeEnum.APARTMENT,
        label="잠실엘스 (공동주택/아파트)",
    ),
    AddressCase(
        address="서울특별시 송파구 송파대로 345",
        expected=PropertyTypeEnum.APARTMENT,
        label="헬리오시티 (공동주택/부속건물 우회)",
    ),
    AddressCase(
        address="서울특별시 강남구 삼성로 212",
        expected=PropertyTypeEnum.APARTMENT,
        label="은마아파트 (공동주택/주거시설)",
    ),
    AddressCase(
        address="서울특별시 서초구 반포대로 275",
        expected=PropertyTypeEnum.APARTMENT,
        label="래미안퍼스티지 (공동주택/부속건물 우회)",
    ),
    # ── 오피스텔 ──
    AddressCase(
        address="서울특별시 강남구 테헤란로4길 6",
        expected=PropertyTypeEnum.OFFICETEL,
        floor_no=10,
        label="강남역센트럴푸르지오시티 (업무시설/오피스텔)",
    ),
    AddressCase(
        address="서울특별시 마포구 마포대로 173",
        expected=PropertyTypeEnum.OFFICETEL,
        floor_no=10,
        label="마포현대하이엘 (업무시설/오피스텔)",
    ),
    # ── 주상복합 (mainPurps=공동주택, 아파트동 조회) ──
    AddressCase(
        address="서울특별시 마포구 마포대로 109",
        expected=PropertyTypeEnum.APARTMENT,
        floor_no=5,
        label="롯데캐슬프레지던트 (공동주택/주상복합)",
    ),
    # ── 순수 단독주택 ──
    AddressCase(
        address="서울특별시 성북구 성북로 170",
        expected=PropertyTypeEnum.DETACHED,
        label="성북동 (단독주택/불당+주택)",
    ),
    AddressCase(
        address="서울특별시 서대문구 포방터4길 10",
        expected=PropertyTypeEnum.DETACHED,
        label="홍은동 (단독주택/주택)",
    ),
    # ── 다가구주택 ──
    AddressCase(
        address="서울특별시 관악구 당곡2길 42-10",
        expected=PropertyTypeEnum.MULTI_FAMILY,
        label="봉천동 (단독주택/다가구4가구)",
    ),
    AddressCase(
        address="서울특별시 마포구 성미산로13길 25",
        expected=PropertyTypeEnum.MULTI_FAMILY,
        label="성산동 (단독주택/다가구7가구)",
    ),
    # ── 주소가 예상과 다른 건물을 가리킨 케이스 ──
    AddressCase(
        address="서울특별시 종로구 평창문화로 75",
        expected=PropertyTypeEnum.OTHERS,
        label="평창문화로75 (의료시설)",
    ),
    AddressCase(
        address="서울특별시 종로구 평창문화로 140",
        expected=PropertyTypeEnum.APARTMENT,
        label="평창문화로140 (공동주택/상가/5층이상)",
    ),
]

# 비주거용 주소 — OTHERS로 분류되어야 함
NON_RESIDENTIAL_ADDRESSES: list[AddressCase] = [
    # ── 판매시설 ──
    AddressCase(
        address="서울특별시 중구 남대문로 81",
        expected=PropertyTypeEnum.OTHERS,
        label="롯데백화점 본점 (판매시설)",
    ),
    # ── 업무시설 (비오피스텔) ──
    AddressCase(
        address="서울특별시 중구 세종대로 136",
        expected=PropertyTypeEnum.OTHERS,
        label="서울파이낸스센터 (자동차관련시설/주차장)",
    ),
    AddressCase(
        address="서울특별시 중구 한강대로 416",
        expected=PropertyTypeEnum.OTHERS,
        label="서울스퀘어 (업무시설)",
    ),
    # ── 숙박시설 ──
    AddressCase(
        address="서울특별시 중구 을지로 30",
        expected=PropertyTypeEnum.OTHERS,
        label="롯데호텔 서울 (판매시설)",
    ),
    AddressCase(
        address="서울특별시 용산구 소월로 322",
        expected=PropertyTypeEnum.OTHERS,
        label="그랜드하얏트 서울 (숙박시설)",
    ),
    # ── 교육시설 ──
    AddressCase(
        address="서울특별시 관악구 관악로 1",
        expected=PropertyTypeEnum.OTHERS,
        label="서울대학교 (교육연구시설)",
    ),
    # ── 의료시설 ──
    AddressCase(
        address="서울특별시 종로구 대학로 101",
        expected=PropertyTypeEnum.OTHERS,
        label="서울대병원 (의료시설?)",
    ),
    # ── 운동시설 ──
    AddressCase(
        address="서울특별시 송파구 올림픽로 25",
        expected=PropertyTypeEnum.OTHERS,
        label="잠실종합운동장 (운동시설?)",
    ),
]

ALL_ADDRESSES = RESIDENTIAL_ADDRESSES + ADDITIONAL_ADDRESSES + NON_RESIDENTIAL_ADDRESSES

# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
def api_keys() -> tuple[str, str]:
    return _load_api_keys()


# ────────────────────────────────────────────
# E2E 테스트
# ────────────────────────────────────────────


@pytest.mark.integration
class TestBuildingLedgerE2E:
    """건축물대장 API → 주택유형 판별 전수 테스트."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "case",
        RESIDENTIAL_ADDRESSES,
        ids=[c.label for c in RESIDENTIAL_ADDRESSES],
    )
    async def test_residential_address(self, api_keys, case: AddressCase):
        """주거용 주소 → 올바른 PropertyTypeEnum 반환 확인."""
        juso_key, building_key = api_keys

        async with httpx.AsyncClient() as http:
            property_type, raw_response = await fetch_and_resolve_property_type(
                address_road=case.address,
                http_client=http,
                juso_api_key=juso_key,
                service_key=building_key,
                floor_no=case.floor_no,
                address_detail=case.address_detail,
            )

        item = _extract_first_item(raw_response)
        main_purps = (item.get("mainPurpsCdNm") or "").strip()
        etc_purps = (item.get("etcPurps") or "").strip()
        regstr_gb = (item.get("regstrGbCdNm") or "").strip()

        print(f"\n  [{case.label}]")
        print(f"    주소: {case.address}")
        print(f"    mainPurpsCdNm: {main_purps}")
        print(f"    etcPurps: {etc_purps}")
        print(f"    regstrGbCdNm: {regstr_gb}")
        print(f"    판별 결과: {property_type.value}")
        print(f"    기대값: {case.expected.value if case.expected else 'any'}")

        if case.expected is not None:
            assert property_type == case.expected, (
                f"[{case.label}] expected={case.expected.value}, "
                f"got={property_type.value} "
                f"(mainPurps={main_purps}, etcPurps={etc_purps})"
            )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "case",
        ADDITIONAL_ADDRESSES,
        ids=[c.label for c in ADDITIONAL_ADDRESSES],
    )
    async def test_additional_address(self, api_keys, case: AddressCase):
        """추가 검증 주소 → 유형 판별 결과 확인 (expected=None이면 결과 출력만)."""
        juso_key, building_key = api_keys

        async with httpx.AsyncClient() as http:
            property_type, raw_response = await fetch_and_resolve_property_type(
                address_road=case.address,
                http_client=http,
                juso_api_key=juso_key,
                service_key=building_key,
                floor_no=case.floor_no,
                address_detail=case.address_detail,
            )

        item = _extract_first_item(raw_response)
        main_purps = (item.get("mainPurpsCdNm") or "").strip()
        etc_purps = (item.get("etcPurps") or "").strip()
        regstr_gb = (item.get("regstrGbCdNm") or "").strip()

        print(f"\n  [{case.label}]")
        print(f"    주소: {case.address}")
        print(f"    mainPurpsCdNm: {main_purps}")
        print(f"    etcPurps: {etc_purps}")
        print(f"    regstrGbCdNm: {regstr_gb}")
        print(f"    판별 결과: {property_type.value}")
        print(f"    기대값: {case.expected.value if case.expected else 'TBD'}")

        if case.expected is not None:
            assert property_type == case.expected, (
                f"[{case.label}] expected={case.expected.value}, "
                f"got={property_type.value} "
                f"(mainPurps={main_purps}, etcPurps={etc_purps})"
            )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "case",
        NON_RESIDENTIAL_ADDRESSES,
        ids=[c.label for c in NON_RESIDENTIAL_ADDRESSES],
    )
    async def test_non_residential_address(self, api_keys, case: AddressCase):
        """비주거용 주소 → OTHERS 반환 확인 (예외 없이 생성 가능)."""
        juso_key, building_key = api_keys

        async with httpx.AsyncClient() as http:
            property_type, raw_response = await fetch_and_resolve_property_type(
                address_road=case.address,
                http_client=http,
                juso_api_key=juso_key,
                service_key=building_key,
                floor_no=case.floor_no,
                address_detail=case.address_detail,
            )

        item = _extract_first_item(raw_response)
        main_purps = (item.get("mainPurpsCdNm") or "").strip()
        etc_purps = (item.get("etcPurps") or "").strip()

        print(f"\n  [{case.label}]")
        print(f"    주소: {case.address}")
        print(f"    mainPurpsCdNm: {main_purps}")
        print(f"    etcPurps: {etc_purps}")
        print(f"    판별 결과: {property_type.value}")

        assert property_type == PropertyTypeEnum.OTHERS, (
            f"[{case.label}] 비주거용이 OTHERS가 아님: "
            f"got={property_type.value} (mainPurps={main_purps})"
        )

    @pytest.mark.asyncio
    async def test_full_sweep_no_exceptions(self, api_keys):
        """전수 조사: 모든 주소가 예외 없이 PropertyTypeEnum을 반환하는지 확인."""
        juso_key, building_key = api_keys
        results: list[dict] = []

        async with httpx.AsyncClient() as http:
            for case in ALL_ADDRESSES:
                try:
                    property_type, raw_response = await fetch_and_resolve_property_type(
                        address_road=case.address,
                        http_client=http,
                        juso_api_key=juso_key,
                        service_key=building_key,
                        floor_no=case.floor_no,
                        address_detail=case.address_detail,
                    )
                    item = _extract_first_item(raw_response)
                    results.append(
                        {
                            "label": case.label,
                            "address": case.address,
                            "result": property_type.value,
                            "expected": case.expected.value if case.expected else "-",
                            "mainPurps": (item.get("mainPurpsCdNm") or "").strip(),
                            "etcPurps": (item.get("etcPurps") or "").strip(),
                            "match": property_type == case.expected
                            if case.expected
                            else True,
                            "error": None,
                        }
                    )
                except Exception as exc:
                    results.append(
                        {
                            "label": case.label,
                            "address": case.address,
                            "result": None,
                            "expected": case.expected.value if case.expected else "-",
                            "mainPurps": "-",
                            "etcPurps": "-",
                            "match": False,
                            "error": str(exc),
                        }
                    )

        # 결과 출력
        print("\n" + "=" * 100)
        print("건축물대장 → 주택유형 판별 전수 조사 결과")
        print("=" * 100)
        print(
            f"{'라벨':<30} {'판별결과':<15} {'기대값':<15} {'주용도':<15} {'기타용도':<20} {'일치'}"
        )
        print("-" * 100)

        failures = []
        errors = []
        for r in results:
            mark = "OK" if r["match"] else "FAIL"
            if r["error"]:
                mark = "ERROR"
                errors.append(r)
            elif not r["match"]:
                failures.append(r)

            print(
                f"{r['label']:<30} "
                f"{(r['result'] or 'ERROR'):<15} "
                f"{r['expected']:<15} "
                f"{r['mainPurps']:<15} "
                f"{r['etcPurps']:<20} "
                f"{mark}"
            )

        print("-" * 100)
        total = len(results)
        ok = sum(1 for r in results if r["match"] and not r["error"])
        print(
            f"합계: {total}건 중 {ok}건 일치, {len(failures)}건 불일치, {len(errors)}건 에러"
        )

        # 에러가 하나라도 있으면 실패
        assert not errors, f"API 호출 에러 {len(errors)}건: {errors}"


# ────────────────────────────────────────────
# 헬퍼
# ────────────────────────────────────────────


def _extract_first_item(raw_response: dict) -> dict:
    """건축물대장 원본 응답에서 첫 번째 item 추출 (테스트 출력용)."""
    try:
        items = raw_response["response"]["body"]["items"]["item"]
        if isinstance(items, dict):
            items = [items]
        return items[0] if items else {}
    except (KeyError, TypeError, IndexError):
        return {}


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":

    async def main():
        juso_key, building_key = _load_api_keys()
        results: list[dict] = []

        print("\n" + "=" * 100)
        print("건축물대장 → 주택유형 판별 전수 조사")
        print("=" * 100)

        async with httpx.AsyncClient() as http:
            for case in ALL_ADDRESSES:
                try:
                    property_type, raw_response = await fetch_and_resolve_property_type(
                        address_road=case.address,
                        http_client=http,
                        juso_api_key=juso_key,
                        service_key=building_key,
                        floor_no=case.floor_no,
                        address_detail=case.address_detail,
                    )
                    item = _extract_first_item(raw_response)
                    main_purps = (item.get("mainPurpsCdNm") or "").strip()
                    etc_purps = (item.get("etcPurps") or "").strip()
                    match = property_type == case.expected if case.expected else True

                    mark = "OK" if match else "FAIL"
                    print(
                        f"  [{mark:>5}] {case.label:<30} "
                        f"→ {property_type.value:<15} "
                        f"(expected={case.expected.value if case.expected else '-':<15}) "
                        f"mainPurps={main_purps}, etcPurps={etc_purps}"
                    )
                    results.append({"label": case.label, "match": match, "error": None})
                except Exception as exc:
                    print(f"  [ERROR] {case.label:<30} → {exc}")
                    results.append(
                        {"label": case.label, "match": False, "error": str(exc)}
                    )

        print("\n" + "-" * 60)
        total = len(results)
        ok = sum(1 for r in results if r["match"] and not r["error"])
        errors = sum(1 for r in results if r["error"])
        print(
            f"합계: {total}건 중 {ok}건 일치, {total - ok - errors}건 불일치, {errors}건 에러"
        )

    asyncio.run(main())
