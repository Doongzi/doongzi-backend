"""주소 → 부동산원 시세 E2E 통합 테스트 (RtechClient).

내가 아는 정보(주소, 건물명)만으로 부동산원 시세 조회까지 되는지 검증한다.
하드코딩된 seq 없이 전체 흐름을 테스트한다.

흐름:
1. 주소 문자열 → JusoClient → ResolvedAddress (bjdong_code, building_name)
2. 법정동코드 기반 아파트 리스트 조회 → RtechClient
3. 건물명 매칭 → SEQ 획득
4. SEQ → 시세 조회 (하한가/상한가 포함)

실행 방법:
    uv run pytest tests/clients/test_rtech_client_e2e.py -v -s -m integration
    uv run python tests/clients/test_rtech_client_e2e.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트 설정
# ────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.domains.price.clients.juso_client import JusoClient  # noqa: E402
from app.domains.price.clients.rtech_client import RtechClient  # noqa: E402

# ────────────────────────────────────────────
# API 키 로드
# ────────────────────────────────────────────


def load_juso_api_keys() -> tuple[str, str]:
    """환경 변수 또는 .env 파일에서 Juso API 키 로드.

    Returns:
        (search_api_key, coord_api_key) 튜플
    """
    search_key = os.environ.get("JUSO_API_KEY", "")
    coord_key = os.environ.get("COORD_API_KEY", "")

    # .env.local 파일 확인
    env_paths = [
        PROJECT_ROOT / ".env.local",
        PROJECT_ROOT
        / "app"
        / "domains"
        / "checklist"
        / "utils"
        / "price"
        / ".env.local",
    ]

    for env_path in env_paths:
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("JUSO_API_KEY=") and not search_key:
                    search_key = line.split("=", 1)[1].strip()
                if line.startswith("COORD_API_KEY=") and not coord_key:
                    coord_key = line.split("=", 1)[1].strip()

    if not search_key:
        pytest.skip("JUSO_API_KEY not found")

    # coord_key가 없으면 search_key 사용
    return search_key, coord_key or search_key


# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
def juso_api_keys() -> tuple[str, str]:
    return load_juso_api_keys()


@pytest.fixture
async def clients(juso_api_keys):
    """JusoClient + RtechClient 세트."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        rtech = RtechClient(http)
        yield {"juso": juso, "rtech": rtech}


# ────────────────────────────────────────────
# E2E 테스트
# ────────────────────────────────────────────


@pytest.mark.integration
class TestE2EAddressToRtechPrice:
    """주소 → 부동산원 시세 E2E 테스트.

    seq를 하드코딩하지 않고, 내가 아는 정보만으로 시세를 조회한다.
    """

    @pytest.mark.asyncio
    async def test_e2e_eojinjae(self, clients):
        """E2E-01: 어진재 - 주소만 알고 시세 조회.

        내가 아는 정보:
        - 주소: 서울특별시 동대문구 회기로 14
        - 건물명: 어진재
        - 전용면적: 약 16㎡
        """
        juso = clients["juso"]
        rtech = clients["rtech"]

        # ════════════════════════════════════════
        # Step 1: 주소 검색 → ResolvedAddress
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 1: 주소 검색 (JusoClient)")
        print("=" * 60)

        address = await juso.resolve(
            keyword="서울특별시 동대문구 회기로 14",
            include_coord=False,
        )

        print(f"  도로명: {address.road_address}")
        print(f"  지번: {address.jibun_address}")
        print(f"  건물명(API): {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        print(f"  시군구: {address.sigungu}")
        print(f"  읍면동: {address.bjdong}")

        # ════════════════════════════════════════
        # Step 2: 법정동코드 파싱
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 2: 법정동코드 파싱")
        print("=" * 60)

        bjdong_code = address.bjdong_code
        reg_code = bjdong_code[:5] if len(bjdong_code) >= 5 else ""
        eub_code = bjdong_code[5:10] if len(bjdong_code) >= 10 else ""

        print(f"  법정동코드: {bjdong_code}")
        print(f"  reg_code (시군구): {reg_code}")
        print(f"  eub_code (읍면동): {eub_code}")

        assert reg_code, "reg_code가 있어야 함"
        assert eub_code, "eub_code가 있어야 함"

        # ════════════════════════════════════════
        # Step 3: 아파트 리스트 조회 (RtechClient)
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 3: 아파트 리스트 조회 (RtechClient)")
        print("=" * 60)

        apt_list = await rtech._get_apt_list(reg_code, eub_code)

        print(f"  검색된 아파트 수: {len(apt_list)}")
        assert len(apt_list) > 0, "아파트 리스트가 있어야 함"

        for i, apt in enumerate(apt_list[:10]):
            print(f"  [{i + 1}] {apt.get('APT_NAME')} (SEQ: {apt.get('SEQ')})")

        # ════════════════════════════════════════
        # Step 4: 건물명 매칭 → SEQ 획득
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 4: 건물명 매칭")
        print("=" * 60)

        # Juso API에서 건물명이 안 나오면 직접 지정
        building_name = address.building_name or "어진재"
        print(f"  찾는 건물명: '{building_name}'")

        matched_apt = rtech._find_apt_by_name(apt_list, building_name)

        if matched_apt:
            seq = matched_apt.get("SEQ")
            apt_name = matched_apt.get("APT_NAME")
            print(f"  매칭 성공: {apt_name} (SEQ: {seq})")
        else:
            print("  매칭 실패!")
            # 전체 리스트 출력해서 확인
            print("  전체 아파트 리스트:")
            for apt in apt_list:
                print(f"    - {apt.get('APT_NAME')}")
            pytest.fail(f"건물명 '{building_name}' 매칭 실패")

        assert seq is not None, "SEQ를 획득해야 함"

        # ════════════════════════════════════════
        # Step 5: 시세 조회 (하한가/상한가 포함)
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 5: 시세 조회 (RtechClient)")
        print("=" * 60)

        exclusive_area = 16.0  # 전용면적
        price_info = await rtech._get_price(seq, exclusive_area)

        assert price_info is not None, "시세 데이터가 있어야 함"
        assert price_info["price"] > 0, "가격이 0보다 커야 함"

        print(f"  입력 전용면적: {exclusive_area}㎡")
        print(f"  조회된 전용면적: {price_info['raw'].get('exclusive_area')}㎡")
        print(f"  평수: {price_info['raw'].get('pyong')}평")
        print(f"  pyong_seq: {price_info['raw'].get('pyong_seq')}")
        print(f"  하한가: {price_info['raw'].get('lower_price')} 만원")
        print(f"  상한가: {price_info['raw'].get('upper_price')} 만원")
        print(f"  OUT_PRICE: {price_info['raw'].get('out_price')}")
        print(
            f"  시세(하한가 기준): {price_info['price']:,}원 ({price_info['price'] / 100_000_000:.2f}억)"
        )

        print("\n" + "=" * 60)
        print("E2E 테스트 완료!")
        print("=" * 60)

    @pytest.mark.asyncio
    async def test_e2e_eojinjae_average_price(self, clients):
        """E2E-01-2: 어진재 - 산술평균 시세 조회.

        _get_price_with_average 메서드를 사용하여
        (상한가 + 하한가) / 2 로 계산한 시세를 조회한다.
        """
        juso = clients["juso"]
        rtech = clients["rtech"]

        # ════════════════════════════════════════
        # Step 1: 주소 검색 → ResolvedAddress
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 1: 주소 검색 (JusoClient)")
        print("=" * 60)

        address = await juso.resolve(
            keyword="서울특별시 동대문구 회기로 14",
            include_coord=False,
        )

        print(f"  도로명: {address.road_address}")
        print(f"  건물명(API): {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")

        # ════════════════════════════════════════
        # Step 2: 법정동코드 파싱
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 2: 법정동코드 파싱")
        print("=" * 60)

        bjdong_code = address.bjdong_code
        reg_code = bjdong_code[:5] if len(bjdong_code) >= 5 else ""
        eub_code = bjdong_code[5:10] if len(bjdong_code) >= 10 else ""

        print(f"  reg_code (시군구): {reg_code}")
        print(f"  eub_code (읍면동): {eub_code}")

        assert reg_code and eub_code, "법정동코드가 올바르게 파싱되어야 함"

        # ════════════════════════════════════════
        # Step 3: 아파트 리스트 조회
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 3: 아파트 리스트 조회")
        print("=" * 60)

        apt_list = await rtech._get_apt_list(reg_code, eub_code)
        print(f"  검색된 아파트 수: {len(apt_list)}")
        assert len(apt_list) > 0, "아파트 리스트가 있어야 함"

        # ════════════════════════════════════════
        # Step 4: 건물명 매칭
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 4: 건물명 매칭")
        print("=" * 60)

        building_name = address.building_name or "어진재"
        matched_apt = rtech._find_apt_by_name(apt_list, building_name)

        assert matched_apt is not None, f"건물명 '{building_name}' 매칭 실패"
        seq = matched_apt.get("SEQ")
        print(f"  매칭 성공: {matched_apt.get('APT_NAME')} (SEQ: {seq})")

        # ════════════════════════════════════════
        # Step 5: 산술평균 시세 조회
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 5: 산술평균 시세 조회 (_get_price_with_average)")
        print("=" * 60)

        exclusive_area = 16.0
        price_info = await rtech._get_price_with_average(seq, exclusive_area)

        assert price_info is not None, "시세 데이터가 있어야 함"
        assert price_info["price"] > 0, "가격이 0보다 커야 함"

        lower_price = price_info["raw"].get("lower_price")
        upper_price = price_info["raw"].get("upper_price")
        average_price = price_info["raw"].get("average_price")
        out_price = price_info["raw"].get("out_price")
        price_source = price_info["raw"].get("price_source")

        print(f"  입력 전용면적: {exclusive_area}㎡")
        print(f"  조회된 전용면적: {price_info['raw'].get('exclusive_area')}㎡")
        print(f"  평수: {price_info['raw'].get('pyong')}평")
        print(f"  pyong_seq: {price_info['raw'].get('pyong_seq')}")
        print(f"  하한가: {lower_price} 만원")
        print(f"  상한가: {upper_price} 만원")
        print(f"  OUT_PRICE: {out_price}")
        print(
            f"  산술평균: {average_price} 만원" if average_price else "  산술평균: N/A"
        )
        print(f"  가격 산출 방식: {price_source}")
        print(
            f"  최종 시세: {price_info['price']:,}원 ({price_info['price'] / 100_000_000:.2f}억)"
        )

        # ════════════════════════════════════════
        # 검증: 산술평균이 제대로 계산되었는지 확인
        # ════════════════════════════════════════
        if lower_price is not None and upper_price is not None:
            # 양쪽 모두 있으면 산술평균으로 계산되어야 함
            expected_average = (float(lower_price) + float(upper_price)) / 2
            assert average_price == expected_average, "산술평균 계산이 정확해야 함"
            expected_price = int(expected_average * 10_000)
            assert price_info["price"] == expected_price, (
                "최종 가격이 산술평균과 일치해야 함"
            )
            assert price_source == "average", "가격 출처가 'average'여야 함"
            print("\n[PASS] 산술평균 로직 검증 성공!")
        elif lower_price is not None:
            # 하한가만 있으면 하한가 사용
            assert average_price is None, "상한가 없으면 산술평균은 None이어야 함"
            expected_price = int(float(lower_price) * 10_000)
            assert price_info["price"] == expected_price, "하한가만 사용해야 함"
            assert price_source == "lower_only", "가격 출처가 'lower_only'여야 함"
            print("\n[WARN] 상한가 없음 - 하한가만 사용")
        else:
            # 둘 다 없으면 OUT_PRICE 사용
            assert average_price is None, "시세범위 없으면 산술평균은 None이어야 함"
            expected_price = int(out_price * 10_000)
            assert price_info["price"] == expected_price, "OUT_PRICE를 사용해야 함"
            assert price_source == "out_price", "가격 출처가 'out_price'여야 함"
            print("\n[WARN] 시세범위 없음 - OUT_PRICE 사용")

        print("\n" + "=" * 60)
        print("산술평균 E2E 테스트 완료!")
        print("=" * 60)

    @pytest.mark.asyncio
    async def test_e2e_full_flow_do_fetch(self, clients):
        """E2E-02: _do_fetch 메서드로 전체 흐름 테스트.

        ResolvedAddress를 직접 만들어서 _do_fetch 호출.
        """
        juso = clients["juso"]
        rtech = clients["rtech"]

        print("\n" + "=" * 60)
        print("E2E-02: _do_fetch 전체 흐름")
        print("=" * 60)

        # Step 1: 주소 검색
        address = await juso.resolve(
            keyword="서울특별시 동대문구 회기로 14",
            include_coord=False,
        )

        # 건물명이 Juso API에서 안 나오면 직접 지정
        if not address.building_name:
            from app.domains.price.address import ResolvedAddress

            address = ResolvedAddress(
                road_address=address.road_address,
                jibun_address=address.jibun_address,
                pnu_code=address.pnu_code,
                bjdong_code=address.bjdong_code,
                sigungu_code=address.sigungu_code,
                sido=address.sido,
                sigungu=address.sigungu,
                bjdong=address.bjdong,
                bonbun=address.bonbun,
                bubun=address.bubun,
                building_name="어진재",  # 직접 지정
                dong=address.dong,
                ho=address.ho,
                lat=address.lat,
                lng=address.lng,
            )

        print(f"  주소: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")

        # Step 2: EnrichedPriceQuery 생성
        from app.domains.price.schemas import EnrichedPriceQuery
        from app.domains.price.enums import HousingType

        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=16.0,
        )

        # Step 3: _do_fetch 호출
        result = await rtech._do_fetch(query)

        if result:
            print(f"\n  source: {result.source}")
            print(f"  price_type: {result.price_type}")
            print(f"  price: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  raw_data: {result.raw_data}")
        else:
            print("\n  결과 없음")

        # 결과가 있어야 함
        assert result is not None, "_do_fetch가 결과를 반환해야 함"
        assert result.price > 0, "가격이 0보다 커야 함"
        assert result.source == "rtech", "source가 rtech여야 함"


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio

    async def main():
        search_key, coord_key = load_juso_api_keys()
        print("Juso API Key 확인")

        async with httpx.AsyncClient() as http:
            juso = JusoClient(http, search_key, coord_key)
            rtech = RtechClient(http)

            print("\n" + "=" * 70)
            print("E2E 테스트: 주소 → 부동산원 시세 (RtechClient)")
            print("=" * 70)

            # ════════════════════════════════════════
            # 내가 아는 정보
            # ════════════════════════════════════════
            my_address = "서울특별시 동대문구 회기로 14"
            my_building_name = "어진재"
            my_area = 16.0

            print("\n입력 정보:")
            print(f"  주소: {my_address}")
            print(f"  건물명: {my_building_name}")
            print(f"  전용면적: {my_area}㎡")

            # ════════════════════════════════════════
            # Step 1: 주소 검색
            # ════════════════════════════════════════
            print("\n[Step 1] 주소 검색 (JusoClient)")
            address = await juso.resolve(my_address, include_coord=False)
            print(f"  도로명: {address.road_address}")
            print(f"  지번: {address.jibun_address}")
            print(f"  건물명(API): {address.building_name}")
            print(f"  법정동코드: {address.bjdong_code}")

            # ════════════════════════════════════════
            # Step 2: 법정동코드 파싱
            # ════════════════════════════════════════
            print("\n[Step 2] 법정동코드 파싱")
            bjdong_code = address.bjdong_code
            reg_code = bjdong_code[:5] if len(bjdong_code) >= 5 else ""
            eub_code = bjdong_code[5:10] if len(bjdong_code) >= 10 else ""
            print(f"  reg_code (시군구): {reg_code}")
            print(f"  eub_code (읍면동): {eub_code}")

            if not reg_code or not eub_code:
                print("  [ERROR] 법정동코드 파싱 실패")
                return

            # ════════════════════════════════════════
            # Step 3: 아파트 리스트 조회
            # ════════════════════════════════════════
            print("\n[Step 3] 아파트 리스트 조회 (RtechClient)")
            apt_list = await rtech._get_apt_list(reg_code, eub_code)

            if not apt_list:
                print("  [ERROR] 아파트 리스트를 찾을 수 없습니다.")
                return

            print(f"  검색된 아파트: {len(apt_list)}개")
            for i, apt in enumerate(apt_list[:10]):
                print(f"    [{i + 1}] {apt.get('APT_NAME')} (SEQ={apt.get('SEQ')})")

            # ════════════════════════════════════════
            # Step 4: 건물명 매칭
            # ════════════════════════════════════════
            building_name = address.building_name or my_building_name
            print(f"\n[Step 4] 건물명 매칭: '{building_name}'")
            matched = rtech._find_apt_by_name(apt_list, building_name)

            if matched:
                seq = matched.get("SEQ")
                print(f"  매칭 성공: {matched.get('APT_NAME')} (SEQ={seq})")
            else:
                print("  매칭 실패!")
                print("  전체 아파트 리스트:")
                for apt in apt_list:
                    print(f"    - {apt.get('APT_NAME')}")
                return

            # ════════════════════════════════════════
            # Step 5: 시세 조회 (디버깅)
            # ════════════════════════════════════════
            print(f"\n[Step 5] 시세 조회 (전용면적: {my_area}㎡)")

            # 디버깅: 원본 API 응답 확인
            from app.domains.price.constants import (
                RTECH_AREA_CODE_ALL,
                RTECH_AREA_FLAG_DEFAULT,
                RTECH_CATEGORY_APARTMENT,
                RTECH_TRADE_CODE_SALE,
                RTECH_TRADE_TYPE_PRICE,
            )

            resp = await http.post(
                "https://www.rtech.or.kr/land/getAreaPriceList.do",
                data={
                    "aptSeq": str(seq),
                    "tradeType": RTECH_TRADE_TYPE_PRICE,
                    "artPart": RTECH_CATEGORY_APARTMENT,
                    "tradeCode": RTECH_TRADE_CODE_SALE,
                    "areaCode": RTECH_AREA_CODE_ALL,
                    "areaFlag": RTECH_AREA_FLAG_DEFAULT,
                },
            )
            price_list = resp.json()
            print(f"\n  [DEBUG] getAreaPriceList 응답 ({len(price_list)}개):")
            for i, item in enumerate(price_list[:5]):
                print(f"    [{i}] {item}")

            # 16㎡에 가장 근접한 면적 찾기 (PYONG이 전용면적 ㎡)
            best_match = None
            min_diff = float("inf")
            for item in price_list:
                area = item.get("PYONG")  # 전용면적 (㎡)
                if area is None:
                    continue
                diff = abs(float(area) - my_area)
                if diff < min_diff:
                    min_diff = diff
                    best_match = item

            if best_match:
                print(
                    f"\n  [DEBUG] 매칭된 면적: PRIV_AREA={best_match.get('PRIV_AREA')}, PYONG={best_match.get('PYONG')}"
                )
                print(f"  [DEBUG] PYONG_SEQ: {best_match.get('PYONG_SEQ')}")

                # 하한가/상한가 조회
                from datetime import datetime

                today = datetime.now().strftime("%Y-%m-%d")
                resp2 = await http.post(
                    "https://www.rtech.or.kr/maktPrc/getMarketPriceAptAreaChangeList.do",
                    data={
                        "aptSeq": str(seq),
                        "pyongSeq": str(best_match.get("PYONG_SEQ")),
                        "categoryCd": RTECH_CATEGORY_APARTMENT,
                        "fnDateToOpenDt": today,
                        "periodYear": "1",
                        "viewAreaType": "PRIV",
                    },
                )
                price_range = resp2.json()
                print(
                    f"\n  [DEBUG] getMarketPriceAptAreaChangeList 응답 (fnDateToOpenDt={today}):"
                )
                print(f"    총 {len(price_range)}개 항목 (최신순)")
                for i, item in enumerate(reversed(price_range[-10:])):
                    print(
                        f"    [{i}] AMT_DT={item.get('AMT_DT')}, S_LOWER={item.get('S_LOWER_PRICE')}, S_UPPER={item.get('S_UPPER_PRICE')}"
                    )

                # 과거 날짜로도 조회해보기
                past_date = "2026-03-13"
                resp3 = await http.post(
                    "https://www.rtech.or.kr/maktPrc/getMarketPriceAptAreaChangeList.do",
                    data={
                        "aptSeq": str(seq),
                        "pyongSeq": str(best_match.get("PYONG_SEQ")),
                        "categoryCd": RTECH_CATEGORY_APARTMENT,
                        "fnDateToOpenDt": past_date,
                        "periodYear": "1",
                        "viewAreaType": "PRIV",
                    },
                )
                price_range2 = resp3.json()
                print(
                    f"\n  [DEBUG] getMarketPriceAptAreaChangeList 응답 (fnDateToOpenDt={past_date}):"
                )
                print(f"    총 {len(price_range2)}개 항목 (최신순)")
                for i, item in enumerate(reversed(price_range2[-10:])):
                    print(
                        f"    [{i}] AMT_DT={item.get('AMT_DT')}, S_LOWER={item.get('S_LOWER_PRICE')}, S_UPPER={item.get('S_UPPER_PRICE')}"
                    )

            price_info = await rtech._get_price(seq, my_area)
            if price_info:
                print(f"\n  시세기준일: {price_info['raw'].get('amt_dt')}")
                print(f"  조회된 전용면적: {price_info['raw'].get('exclusive_area')}㎡")
                print(f"  평수: {price_info['raw'].get('pyong')}평")
                print(f"  하한가: {price_info['raw'].get('lower_price')} 만원")
                print(f"  상한가: {price_info['raw'].get('upper_price')} 만원")
                print(
                    f"  시세: {price_info['price']:,}원 ({price_info['price'] / 100_000_000:.2f}억)"
                )
            else:
                print("  시세 조회 실패!")

            print("\n" + "=" * 70)
            print("E2E 테스트 완료!")
            print("=" * 70)

    asyncio.run(main())
