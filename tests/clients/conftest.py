"""클라이언트 테스트 전용 fixture 및 스텁.

clients/*_client.py 가 import 하는 모듈(schemas, enums, address, constants, exceptions)이
아직 물리적으로 존재하지 않을 수 있으므로, 테스트에서 사용할 동일 구조의 스텁과
공통 fixture를 제공한다.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트를 sys.path 에 추가
# ────────────────────────────────────────────

PROJECT_ROOT = (
    Path(__file__).resolve().parent.parent.parent
)  # tests/clients/ → project root
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

PRICE_PKG = "app.domains.price"
PRICE_PKG_FS = PROJECT_ROOT / "app" / "domains" / "price"


# ────────────────────────────────────────────
# 스텁 모듈 등록 (실제 모듈이 없을 때 대체)
# ────────────────────────────────────────────


def _ensure_package(dotted: str, fs_path: Path) -> ModuleType:
    """dotted 이름의 패키지가 sys.modules 에 없으면 __path__ 를 가진 패키지로 등록."""
    if dotted in sys.modules:
        mod = sys.modules[dotted]
    else:
        mod = ModuleType(dotted)
        sys.modules[dotted] = mod
    # 패키지로 인식되려면 __path__ 가 필수
    if not hasattr(mod, "__path__"):
        mod.__path__ = [str(fs_path)]
    mod.__package__ = dotted
    return mod


def _ensure_stub_modules():
    """
    클라이언트가 import 하는 모듈이 없으면 스텁으로 등록한다.
    이미 실제 모듈이 존재하면 건드리지 않는다.

    핵심: 부모 패키지를 __path__ 를 가진 패키지로 등록해야
    하위 서브패키지(clients/) import 가 정상 동작한다.
    """
    # ── 부모 패키지 경로 보장 (반드시 스텁 등록 전에) ──
    _ensure_package("app", PROJECT_ROOT / "app")
    _ensure_package("app.domains", PROJECT_ROOT / "app" / "domains")
    _ensure_package(PRICE_PKG, PRICE_PKG_FS)

    # ── enums ──
    if f"{PRICE_PKG}.enums" not in sys.modules:
        mod = ModuleType(f"{PRICE_PKG}.enums")

        class PriceSource(str, Enum):
            RTECH = "rtech"
            REALTYPRICE = "realtyprice"
            HOMETAX = "hometax"
            SAFE_JEONSE = "safe_jeonse"
            REAL_TRANSACTION = "real_transaction"
            PRESALE = "presale"
            FALLBACK_MANUAL = "fallback_manual"

        class HousingType(str, Enum):
            APARTMENT = "apartment"
            OFFICETEL = "officetel"
            VILLA = "villa"
            DETACHED = "detached"
            DAGAGU = "dagagu"

            def is_group_a(self) -> bool:
                return self in {HousingType.APARTMENT, HousingType.OFFICETEL}

            def is_group_b(self) -> bool:
                return not self.is_group_a()

            @property
            def is_detached_like(self) -> bool:
                return self in {HousingType.DETACHED, HousingType.DAGAGU}

            @property
            def is_villa(self) -> bool:
                return self == HousingType.VILLA

        mod.PriceSource = PriceSource
        mod.HousingType = HousingType
        sys.modules[f"{PRICE_PKG}.enums"] = mod

    # ── address ──
    if f"{PRICE_PKG}.address" not in sys.modules:
        mod = ModuleType(f"{PRICE_PKG}.address")

        @dataclass
        class ResolvedAddress:
            road_address: str = ""
            jibun_address: str = ""
            pnu_code: str = ""
            bjdong_code: str = ""
            sigungu_code: str = ""
            sido: str = ""
            sigungu: str = ""
            bjdong: str = ""
            bonbun: str = "0"
            bubun: str = "0"
            building_name: str | None = None
            dong: str | None = None
            ho: str | None = None
            lat: float | None = None  # 위도
            lng: float | None = None  # 경도

        mod.ResolvedAddress = ResolvedAddress
        sys.modules[f"{PRICE_PKG}.address"] = mod

    # ── schemas ──
    if f"{PRICE_PKG}.schemas" not in sys.modules:
        mod = ModuleType(f"{PRICE_PKG}.schemas")

        @dataclass
        class EnrichedPriceQuery:
            address: Any = None
            housing_type: Any = None
            exclusive_area: float = 84.0
            dong: str | None = None
            ho: str | None = None
            floor: int | None = None
            completion_date: datetime | None = None
            deposit: int | None = None

            def is_lowest_floor(self) -> bool:
                if self.floor is None:
                    return False
                return self.floor <= 2

            def is_within_one_year_of_completion(self) -> bool:
                if self.completion_date is None:
                    return False
                one_year_ago = datetime.now(UTC) - timedelta(days=365)
                return self.completion_date > one_year_ago

        @dataclass
        class PriceResult:
            source: str = ""
            price: int = 0
            price_type: str = ""
            raw_data: dict = field(default_factory=dict)
            retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))

        @dataclass
        class PriceServiceResult:
            source: str = ""
            price: int = 0
            price_type: str = ""
            rank: int = 0
            raw_data: dict = field(default_factory=dict)
            cached: bool = False
            requires_manual_input: bool = False
            retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))

        mod.EnrichedPriceQuery = EnrichedPriceQuery
        mod.PriceResult = PriceResult
        mod.PriceServiceResult = PriceServiceResult
        sys.modules[f"{PRICE_PKG}.schemas"] = mod

    # ── constants ──
    if f"{PRICE_PKG}.constants" not in sys.modules:
        mod = ModuleType(f"{PRICE_PKG}.constants")
        mod.MAX_RETRIES = 3
        mod.RETRY_BACKOFF_BASE = 0.5
        mod.SOURCE_TIMEOUT = {}
        mod.DEFAULT_TIMEOUT = 5.0
        mod.JUSO_API_TIMEOUT = 5.0
        # R-Tech 상수
        mod.RTECH_BASE_URL = "https://www.rtech.or.kr"
        mod.RTECH_DEFAULT_HEADERS = {
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://www.rtech.or.kr/land/landMap.do",
        }
        mod.RTECH_TRADE_TYPE_PRICE = "1"
        mod.RTECH_TRADE_CODE_SALE = "1"
        mod.RTECH_TRADE_CODE_JEONSE = "2"
        mod.RTECH_AREA_CODE_ALL = "0"
        mod.RTECH_AREA_FLAG_DEFAULT = "10000000"
        mod.RTECH_CATEGORY_APARTMENT = "1"
        mod.RTECH_CATEGORY_OFFICETEL = "4"
        sys.modules[f"{PRICE_PKG}.constants"] = mod

    # ── exceptions ──
    if f"{PRICE_PKG}.exceptions" not in sys.modules:
        mod = ModuleType(f"{PRICE_PKG}.exceptions")

        class DataParsingError(Exception):
            def __init__(self, source: str, detail: str):
                self.source = source
                self.detail = detail
                super().__init__(f"[{source}] {detail}")

        class AddressResolutionError(Exception):
            def __init__(self, keyword: str, detail: str):
                self.keyword = keyword
                self.detail = detail
                super().__init__(f"주소 해석 실패({keyword}): {detail}")

        mod.DataParsingError = DataParsingError
        mod.AddressResolutionError = AddressResolutionError
        sys.modules[f"{PRICE_PKG}.exceptions"] = mod


# 모듈 로드 시점에 스텁 등록
_ensure_stub_modules()


# ────────────────────────────────────────────
# 스텁에서 다시 import (fixture 에서 사용)
# ────────────────────────────────────────────

_enums = sys.modules[f"{PRICE_PKG}.enums"]
_addr = sys.modules[f"{PRICE_PKG}.address"]
_schemas = sys.modules[f"{PRICE_PKG}.schemas"]

PriceSource = _enums.PriceSource
HousingType = _enums.HousingType
ResolvedAddress = _addr.ResolvedAddress
EnrichedPriceQuery = _schemas.EnrichedPriceQuery
PriceResult = _schemas.PriceResult


# ────────────────────────────────────────────
# Fixture 데이터 로드 헬퍼
# ────────────────────────────────────────────

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixture(client_name: str, filename: str) -> str:
    """fixtures/<client_name>/<filename> 내용을 문자열로 반환."""
    path = FIXTURES_DIR / client_name / filename
    return path.read_text(encoding="utf-8")


def load_json_fixture(client_name: str, filename: str) -> dict | list:
    """fixtures/<client_name>/<filename>.json 을 JSON 파싱하여 반환.

    filename 에 확장자가 없으면 .json 을 자동 추가한다.
    """
    if not filename.endswith(".json"):
        filename = f"{filename}.json"
    return json.loads(load_fixture(client_name, filename))


# ────────────────────────────────────────────
# Mock HTTP 헬퍼
# ────────────────────────────────────────────


def make_mock_client(handler) -> httpx.AsyncClient:
    """URL 패턴별 핸들러로 MockTransport 기반 AsyncClient를 생성한다."""
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport)


# ────────────────────────────────────────────
# 공통 Fixtures
# ────────────────────────────────────────────


@pytest.fixture
def sample_address() -> ResolvedAddress:
    """테스트용 ResolvedAddress (서울 강남구 역삼동 아파트 기준)."""
    return ResolvedAddress(
        road_address="서울특별시 강남구 테헤란로 212",
        jibun_address="서울특별시 강남구 역삼동 718-2",
        pnu_code="1168010100101230045",
        bjdong_code="1168010100",
        sigungu_code="11680",
        sido="서울특별시",
        sigungu="강남구",
        bjdong="역삼동",
        bonbun="718",
        bubun="2",
        building_name="멀티캠퍼스",
        dong="101",
        ho="301",
    )


@pytest.fixture
def sample_query(sample_address) -> EnrichedPriceQuery:
    """테스트용 EnrichedPriceQuery (아파트, 전용 84㎡)."""
    return EnrichedPriceQuery(
        address=sample_address,
        housing_type=HousingType.APARTMENT,
        exclusive_area=84.0,
        dong="101",
        ho="301",
    )


@pytest.fixture
def detached_query(sample_address) -> EnrichedPriceQuery:
    """테스트용 EnrichedPriceQuery (단독주택)."""
    return EnrichedPriceQuery(
        address=sample_address,
        housing_type=HousingType.DETACHED,
        exclusive_area=120.0,
        dong=None,
        ho=None,
    )
