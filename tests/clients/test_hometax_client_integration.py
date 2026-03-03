"""HometaxClient 통합 테스트.

실제 홈택스 API(teht.hometax.go.kr)를 호출하여 클라이언트 동작을 검증한다.
API 키 불필요 (공개 JSON API), 네트워크 환경에서 실행해야 한다.

실행 방법:
    uv run pytest tests/clients/test_hometax_client_integration.py -v -s
    uv run python tests/clients/test_hometax_client_integration.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트 설정
# ────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ────────────────────────────────────────────
# 의존성 스텁
# ────────────────────────────────────────────


class PriceSource(str, Enum):
    HOMETAX = "hometax"


class HousingType(str, Enum):
    OFFICETEL = "officetel"
    APARTMENT = "apartment"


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
    lat: float | None = None
    lng: float | None = None


@dataclass
class PriceResult:
    source: str = ""
    price: int = 0
    price_type: str = ""
    raw_data: dict = field(default_factory=dict)
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class EnrichedPriceQuery:
    address: Any = None
    housing_type: Any = None
    exclusive_area: float = 84.0
    dong: str | None = None
    ho: str | None = None


# ────────────────────────────────────────────
# conftest 스텁 등록 (HometaxClient import 전에 필요)
# ────────────────────────────────────────────
import tests.clients.conftest  # noqa: F401, E402

from app.domains.checklist.utils.price.clients.hometax_client import HometaxClient  # noqa: E402


# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
async def hometax_client():
    """
    실제 홈택스 API를 호출하는 HometaxClient를 생성한다.

    Output:
        HometaxClient: 실제 API를 호출하는 클라이언트 인스턴스

    Description:
        - httpx.AsyncClient를 내부적으로 생성하여 HometaxClient에 주입한다.
        - fixture 종료 시 http 클라이언트가 자동으로 닫힌다.
    """
    async with httpx.AsyncClient() as http:
        yield HometaxClient(http_client=http)


# ────────────────────────────────────────────
# 통합 테스트 — 개별 API 단계
# ────────────────────────────────────────────


@pytest.mark.integration
class TestHometaxApiSteps:
    """홈택스 개별 API 단계 호출 검증."""

    @pytest.mark.asyncio
    async def test_health_check(self, hometax_client):
        """HT-01: API 가용성 확인 (R06 빈 요청)."""
        result = await hometax_client.health_check()
        print(f"\n[health_check] 결과: {result}")
        assert result is True

    @pytest.mark.asyncio
    async def test_r06_search_road_name(self, hometax_client):
        """HT-02: R06 도로명 검색 — 회기로."""
        roads = await hometax_client._search_road_name("회기로")
        print(f"\n[R06 도로명 검색 — 회기로] 결과: {len(roads)}개")
        if roads:
            for r in roads[:5]:
                print(
                    f"  {r.get('sidoNm')} {r.get('sggNm')} {r.get('ymdgNm')} "
                    f"{r.get('roadNm')} (roadNmCd: {r.get('roadNmCd')})"
                )
        assert len(roads) > 0
        assert "roadNmCd" in roads[0]
        assert "roadNm" in roads[0]

    @pytest.mark.asyncio
    async def test_r01_search_buildings_by_address(self, hometax_client):
        """HT-03: R01 법정동 건물 검색 — 강북구 수유동 50-8."""
        addr_key = {"ld_cd": "1130510300", "bunj": "50", "ho": "8"}
        buildings = await hometax_client._search_buildings(addr_key)
        print(f"\n[R01 건물 검색 — 수유동 50-8] 결과: {len(buildings)}개")
        if buildings:
            for b in buildings[:5]:
                print(
                    f"  {b.get('kabSctrBldBlckAdr')} "
                    f"(kabSctrBldNo: {b.get('kabSctrBldNo')})"
                )
        assert len(buildings) > 0
        # 신화아트빌이 포함되어야 한다
        names = [b.get("kabSctrBldBlckAdr", "") for b in buildings]
        assert any("신화아트빌" in n for n in names)

    @pytest.mark.asyncio
    async def test_r01_search_buildings_empty(self, hometax_client):
        """HT-04: R01 존재하지 않는 주소 → 빈 목록."""
        addr_key = {"ld_cd": "0000000000", "bunj": "0", "ho": "0"}
        buildings = await hometax_client._search_buildings(addr_key)
        print(f"\n[R01 없는 주소] 결과: {len(buildings)}개")
        assert buildings == []

    @pytest.mark.asyncio
    async def test_r02_building_dongs(self, hometax_client):
        """HT-05: R02 건물동 조회 — 신화아트빌(86729)."""
        dongs = await hometax_client._get_building_dongs(86729)
        print(f"\n[R02 동 목록 — 86729] 결과: {len(dongs)}개")
        if dongs:
            for d in dongs:
                print(f"  동: {d.get('kabSctrBldDnadr')}")
        assert len(dongs) >= 1

    @pytest.mark.asyncio
    async def test_r03_building_floors(self, hometax_client):
        """HT-06: R03 건물층 조회 — 신화아트빌(86729)."""
        floors = await hometax_client._get_building_floors(86729)
        print(f"\n[R03 층 목록 — 86729] 결과: {len(floors)}개")
        if floors:
            for f in floors:
                print(
                    f"  {f.get('kabSctrBldFlorAdr')} "
                    f"(kabSctrBldFlorNo: {f.get('kabSctrBldFlorNo')})"
                )
        assert len(floors) >= 1
        assert floors[0].get("kabSctrBldFlorNo") is not None

    @pytest.mark.asyncio
    async def test_r04_building_hos(self, hometax_client):
        """HT-07: R04 건물호 조회 — 86729, 지상층1."""
        hos = await hometax_client._get_building_hos(86729, 1000000001)
        print(f"\n[R04 호 목록 — 86729 / 지상층1] 결과: {len(hos)}개")
        if hos:
            for h in hos:
                print(
                    f"  호: {h.get('kabSctrBldHoAdr')} "
                    f"(kabSctrBldHoNo: {h.get('kabSctrBldHoNo')}, "
                    f"dplcYn: {h.get('dplcYn')})"
                )
        assert len(hos) >= 1
        assert hos[0].get("kabSctrBldHoNo") is not None

    @pytest.mark.asyncio
    async def test_r05_standard_price(self, hometax_client):
        """HT-08: R05 기준시가 조회 — 86729 / 지상층1 / 101호."""
        prices = await hometax_client._get_standard_price(
            bld_no=86729,
            flor_no=1000000001,
            ho_no=1,
        )
        print(f"\n[R05 기준시가 — 86729 / 지상층1 / 101호] 결과: {len(prices)}건")
        if prices:
            for p in prices:
                print(
                    f"  {p.get('notcDt')} — "
                    f"{p.get('notcPrc'):,}원/㎡, "
                    f"면적: {p.get('bldTotaSfl')}㎡"
                )
        assert len(prices) >= 1
        latest = max(prices, key=lambda p: p.get("notcDt", ""))
        assert latest["notcPrc"] > 0
        assert latest["bldTotaSfl"] > 0


# ────────────────────────────────────────────
# 통합 테스트 — 전체 체인 (_do_fetch)
# ────────────────────────────────────────────


@pytest.mark.integration
class TestHometaxFullChain:
    """법정동 경로 R01→R02→R03→R04→R05 전체 체인 검증."""

    @pytest.mark.asyncio
    async def test_do_fetch_suyudong(self, hometax_client):
        """HT-09: 강북구 수유동 50-8 신화아트빌 → 기준시가 4,452,000원."""
        address = ResolvedAddress(
            road_address="서울특별시 강북구 한천로 1049",
            jibun_address="서울특별시 강북구 수유동 50-8",
            pnu_code="1130510300105000008",
            bjdong_code="1130510300",
            sigungu_code="11305",
            sido="서울특별시",
            sigungu="강북구",
            bjdong="수유동",
            bonbun="50",
            bubun="8",
            building_name="신화아트빌",
            dong="1",
            ho="101",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.OFFICETEL,
            exclusive_area=30.47,
            dong="1",
            ho="101",
        )

        result = await hometax_client._do_fetch(query)

        print("\n[do_fetch — 수유동 50-8 신화아트빌]")
        if result:
            print(f"  source: {result.source}")
            print(f"  price: {result.price:,}원/㎡")
            print(f"  price_type: {result.price_type}")
            print(f"  raw_data: {result.raw_data}")
            assert result.source == "hometax"
            assert result.price_type == "국세청기준시가"
            assert result.price > 0
            assert result.raw_data["kabSctrBldNo"] == 86729
        else:
            pytest.fail("결과가 None입니다")

    @pytest.mark.asyncio
    async def test_do_fetch_nonexistent_address(self, hometax_client):
        """HT-10: 존재하지 않는 주소 → None."""
        address = ResolvedAddress(
            bjdong_code="0000000000",
            bonbun="0",
            bubun="0",
            building_name="없는건물",
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.OFFICETEL,
            exclusive_area=30.0,
        )

        result = await hometax_client._do_fetch(query)

        print("\n[do_fetch — 없는 주소]")
        print(f"  결과: {result}")
        assert result is None


# ────────────────────────────────────────────
# 통합 테스트 — 도로명 경로
# ────────────────────────────────────────────


@pytest.mark.integration
class TestHometaxRoadNamePath:
    """도로명 경로 R06 → R01(inqrCl=2) 검증."""

    @pytest.mark.asyncio
    async def test_road_name_to_building_list(self, hometax_client):
        """HT-11: 도로명(회기로) → roadNmCd → 건물 목록."""
        # Step 1: R06 도로명 검색
        roads = await hometax_client._search_road_name("회기로")
        assert len(roads) > 0
        road_nm_cd = roads[0].get("roadNmCd", "")
        print(f"\n[도로명 경로] R06 결과: roadNmCd={road_nm_cd}")

        # Step 2: R01 도로명코드로 건물 검색
        buildings = await hometax_client._search_buildings_by_road(road_nm_cd)
        print(f"  R01(도로명) 건물 수: {len(buildings)}개")
        if buildings:
            for b in buildings[:5]:
                print(
                    f"    {b.get('kabSctrBldBlckAdr')} "
                    f"(kabSctrBldNo: {b.get('kabSctrBldNo')})"
                )
        # 도로명 코드가 유효하면 건물이 존재할 수 있음
        # (빈 결과도 API 오류가 아니므로 타입만 확인)
        assert isinstance(buildings, list)


# ────────────────────────────────────────────
# 통합 테스트 — API 응답 구조 검증
# ────────────────────────────────────────────


@pytest.mark.integration
class TestHometaxApiResponseStructure:
    """홈택스 API 응답 구조 검증."""

    @pytest.mark.asyncio
    async def test_r01_response_keys(self, hometax_client):
        """HT-12: R01 응답 구조 — 건물 항목 필수 키 확인."""
        addr_key = {"ld_cd": "1130510300", "bunj": "50", "ho": "8"}
        buildings = await hometax_client._search_buildings(addr_key)
        assert len(buildings) > 0

        bld = buildings[0]
        print(f"\n[R01 응답 키] {list(bld.keys())}")

        required_keys = {"kabSctrBldNo", "kabSctrBldBlckAdr"}
        assert required_keys.issubset(set(bld.keys()))

    @pytest.mark.asyncio
    async def test_r05_response_keys(self, hometax_client):
        """HT-13: R05 응답 구조 — 기준시가 항목 필수 키 확인."""
        prices = await hometax_client._get_standard_price(86729, 1000000001, 1)
        assert len(prices) > 0

        p = prices[0]
        print(f"\n[R05 응답 키] {list(p.keys())}")

        required_keys = {"notcDt", "notcPrc", "bldTotaSfl"}
        assert required_keys.issubset(set(p.keys()))

    @pytest.mark.asyncio
    async def test_r06_response_keys(self, hometax_client):
        """HT-14: R06 응답 구조 — 도로명 항목 필수 키 확인."""
        roads = await hometax_client._search_road_name("회기로")
        assert len(roads) > 0

        r = roads[0]
        print(f"\n[R06 응답 키] {list(r.keys())}")

        required_keys = {"roadNmCd", "roadNm", "sidoNm", "sggNm"}
        assert required_keys.issubset(set(r.keys()))


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio

    async def main() -> None:
        """
        HometaxClient 통합 테스트를 직접 실행한다.

        Description:
            - 모든 API 단계(R01~R06)와 전체 체인(_do_fetch)을 순차 테스트한다.
            - pytest 없이 `python test_hometax_client_integration.py`로 실행 가능.
        """
        print("=" * 60)
        print("HometaxClient 통합 테스트")
        print("=" * 60)

        async with httpx.AsyncClient() as http:
            client = HometaxClient(http_client=http)

            # 1. Health check
            print("\n[1] Health Check")
            healthy = await client.health_check()
            print(f"  결과: {'OK' if healthy else 'FAIL'}")
            if not healthy:
                print("  홈택스 API에 접근할 수 없습니다.")
                return

            # 2. R06 도로명 검색
            print("\n[2] R06 도로명 검색 (회기로)")
            roads = await client._search_road_name("회기로")
            print(f"  결과: {len(roads)}개")
            if roads:
                for r in roads[:3]:
                    print(
                        f"    {r.get('sidoNm')} {r.get('sggNm')} "
                        f"{r.get('ymdgNm')} {r.get('roadNm')}"
                    )

            # 3. R01 건물 검색 (수유동 50-8)
            print("\n[3] R01 건물 검색 (강북구 수유동 50-8)")
            addr_key = {"ld_cd": "1130510300", "bunj": "50", "ho": "8"}
            buildings = await client._search_buildings(addr_key)
            print(f"  결과: {len(buildings)}개")
            if buildings:
                for b in buildings[:3]:
                    print(
                        f"    {b.get('kabSctrBldBlckAdr')} "
                        f"(No: {b.get('kabSctrBldNo')})"
                    )

            if not buildings:
                print("  건물 없음, 이후 테스트 건너뜀")
                return

            bld_no = buildings[0]["kabSctrBldNo"]

            # 4. R02 동 목록
            print(f"\n[4] R02 동 목록 (kabSctrBldNo={bld_no})")
            dongs = await client._get_building_dongs(bld_no)
            print(f"  결과: {len(dongs)}개")
            for d in dongs:
                print(f"    {d.get('kabSctrBldDnadr')}")

            # 5. R03 층 목록
            print(f"\n[5] R03 층 목록 (kabSctrBldNo={bld_no})")
            floors = await client._get_building_floors(bld_no)
            print(f"  결과: {len(floors)}개")
            for f in floors:
                print(
                    f"    {f.get('kabSctrBldFlorAdr')} "
                    f"(No: {f.get('kabSctrBldFlorNo')})"
                )

            if not floors:
                return

            flor_no = floors[0]["kabSctrBldFlorNo"]

            # 6. R04 호 목록
            print(f"\n[6] R04 호 목록 (flor={flor_no})")
            hos = await client._get_building_hos(bld_no, flor_no)
            print(f"  결과: {len(hos)}개")
            for h in hos:
                print(
                    f"    호: {h.get('kabSctrBldHoAdr')} "
                    f"(No: {h.get('kabSctrBldHoNo')}, dplcYn: {h.get('dplcYn')})"
                )

            if not hos:
                return

            ho_no = hos[0]["kabSctrBldHoNo"]
            dplc_yn = hos[0].get("dplcYn", "N")

            # 7. R05 기준시가
            print(f"\n[7] R05 기준시가 (ho={ho_no})")
            prices = await client._get_standard_price(bld_no, flor_no, ho_no, dplc_yn)
            print(f"  결과: {len(prices)}건")
            for p in prices:
                print(
                    f"    {p.get('notcDt')} — "
                    f"{p.get('notcPrc'):,}원/㎡, "
                    f"면적: {p.get('bldTotaSfl')}㎡"
                )

            # 8. 전체 흐름 (_do_fetch)
            print("\n[8] 전체 흐름 (_do_fetch) — 수유동 50-8 신화아트빌")
            address = ResolvedAddress(
                road_address="서울특별시 강북구 한천로 1049",
                jibun_address="서울특별시 강북구 수유동 50-8",
                pnu_code="1130510300105000008",
                bjdong_code="1130510300",
                sigungu_code="11305",
                sido="서울특별시",
                sigungu="강북구",
                bjdong="수유동",
                bonbun="50",
                bubun="8",
                building_name="신화아트빌",
                dong="1",
                ho="101",
            )
            query = EnrichedPriceQuery(
                address=address,
                housing_type=HousingType.OFFICETEL,
                exclusive_area=30.47,
                dong="1",
                ho="101",
            )
            result = await client._do_fetch(query)
            if result:
                print(f"  source: {result.source}")
                print(f"  price: {result.price:,}원/㎡")
                print(f"  price_type: {result.price_type}")
                print(f"  raw_data: {result.raw_data}")
            else:
                print("  결과 없음")

        print("\n" + "=" * 60)
        print("테스트 완료")
        print("=" * 60)

    asyncio.run(main())
