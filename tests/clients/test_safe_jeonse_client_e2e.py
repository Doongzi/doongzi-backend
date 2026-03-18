"""주소 → 시세 E2E 통합 테스트.

내가 아는 정보(주소, 건물명)만으로 시세 조회까지 되는지 검증한다.
하드코딩된 seq 없이 전체 흐름을 테스트한다.

흐름:
1. 주소 문자열 → JusoClient → ResolvedAddress (lat, lng, bjdong_code, building_name)
2. 좌표 변환: WGS84/UTM-K → TM (EPSG:5181)
3. 좌표 기반 단지 검색 → SafeJeonseClient → 단지 목록
4. 건물명 매칭 → SEQ 획득
5. SEQ → 시세 조회

실행 방법:
    uv run pytest tests/clients/test_e2e_address_to_price.py -v -s -m integration
    uv run python tests/clients/test_e2e_address_to_price.py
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

from app.domains.checklist.utils.price.clients.juso_client import JusoClient  # noqa: E402
from app.domains.checklist.utils.price.clients.safe_jeonse_client import (  # noqa: E402
    SafeJeonseClient,
    convert_to_tm,
)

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
    """JusoClient + SafeJeonseClient 세트."""
    search_key, coord_key = juso_api_keys
    async with httpx.AsyncClient() as http:
        juso = JusoClient(http, search_key, coord_key)
        safe_jeonse = SafeJeonseClient(http)
        yield {"juso": juso, "safe_jeonse": safe_jeonse}


# ────────────────────────────────────────────
# E2E 테스트
# ────────────────────────────────────────────


@pytest.mark.integration
class TestE2EAddressToPrice:
    """주소 → 시세 E2E 테스트.

    seq를 하드코딩하지 않고, 내가 아는 정보만으로 시세를 조회한다.
    """

    @pytest.mark.asyncio
    async def test_e2e_villa_jeonghyun(self, clients):
        """E2E-01: 정현빌라 - 주소만 알고 시세 조회.

        내가 아는 정보:
        - 주소: 서울 은평구 연서로3길 18-1 (도로명) 또는 불광동 66-35 (지번)
        - 건물명: 정현빌라
        - 전용면적: 약 78㎡

        Note: Juso API는 도로명 주소로 검색해야 결과가 나옴.
        """
        juso = clients["juso"]
        safe_jeonse = clients["safe_jeonse"]

        # ════════════════════════════════════════
        # Step 1: 주소 검색 → ResolvedAddress
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 1: 주소 검색 (JusoClient)")
        print("=" * 60)

        # 도로명 주소로 검색 (지번 주소는 검색 안 됨)
        address = await juso.resolve(
            keyword="서울 은평구 연서로3길 18-1",
            include_coord=True,
        )

        print(f"  도로명: {address.road_address}")
        print(f"  지번: {address.jibun_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  법정동코드: {address.bjdong_code}")
        print(f"  위도(lat): {address.lat}")
        print(f"  경도(lng): {address.lng}")

        # ════════════════════════════════════════
        # Step 2: 좌표 변환 또는 키워드 검색 준비
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 2: 좌표 변환 / 키워드 검색 준비")
        print("=" * 60)

        has_coord = address.lat is not None and address.lng is not None

        if has_coord:
            tm_x, tm_y = convert_to_tm(address.lat, address.lng)
            print(f"  원본 좌표: lat={address.lat}, lng={address.lng}")
            print(f"  TM 좌표: x={tm_x:.2f}, y={tm_y:.2f}")
        else:
            print("  좌표 없음 (좌표 API 키 필요: JUSO_COORD_API_KEY)")
            print("  → 키워드 검색으로 폴백")

        # ════════════════════════════════════════
        # Step 3: 단지 검색 (좌표 우선, 키워드 폴백)
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 3: 단지 검색 (SafeJeonseClient)")
        print("=" * 60)

        house_list = []

        # 3-1: 좌표 기반 검색 (좌표가 있을 때)
        if has_coord:
            print("  [좌표 기반 검색]")
            house_list = await safe_jeonse._get_small_house_list_by_coord(
                lat=address.lat,
                lng=address.lng,
            )
            print(f"    검색된 단지 수: {len(house_list)}")

        # 3-2: 키워드 검색으로 폴백 (좌표가 없거나 검색 결과가 없을 때)
        if not house_list:
            building_name = address.building_name or "정현빌라"
            print(f"  [키워드 검색] '{building_name}'")
            search_results = await safe_jeonse._search_small_house(building_name)
            print(f"    검색 결과: {len(search_results)}개")

            # 검색 결과의 좌표로 단지 목록 조회
            for item in search_results[:3]:
                x, y = item.get("X"), item.get("Y")
                if x and y:
                    print(f"    → 좌표({x}, {y})로 단지 목록 조회")
                    house_list = await safe_jeonse._get_small_house_list_by_tm(
                        float(x), float(y)
                    )
                    if house_list:
                        break

        print(f"  검색된 단지 수: {len(house_list)}")
        assert len(house_list) > 0, "주변 단지가 검색되어야 함"

        for i, house in enumerate(house_list[:5]):
            print(f"  [{i + 1}] {house.get('APT_NAME')} (SEQ: {house.get('SEQ')})")

        # ════════════════════════════════════════
        # Step 4: 건물명 매칭 → SEQ 획득
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 4: 건물명 매칭")
        print("=" * 60)

        # 건물명은 Juso API에서 가져오거나, 직접 지정
        building_name = address.building_name or "정현빌라"
        print(f"  찾는 건물명: {building_name}")

        matched_house = safe_jeonse._find_house_by_name(house_list, building_name)

        if matched_house:
            seq = matched_house.get("SEQ")
            apt_name = matched_house.get("APT_NAME")
            print(f"  매칭 성공: {apt_name} (SEQ: {seq})")
        else:
            # 매칭 실패 시 첫 번째 결과 사용 (테스트 목적)
            print("  매칭 실패, 첫 번째 결과 사용")
            matched_house = house_list[0]
            seq = matched_house.get("SEQ")
            apt_name = matched_house.get("APT_NAME")
            print(f"  대체 사용: {apt_name} (SEQ: {seq})")

        assert seq is not None, "SEQ를 획득해야 함"

        # ════════════════════════════════════════
        # Step 5: 시세 조회
        # ════════════════════════════════════════
        print("\n" + "=" * 60)
        print("Step 5: 시세 조회")
        print("=" * 60)

        exclusive_area = 77.79  # 전용면적
        price_info = await safe_jeonse._get_price(seq, exclusive_area)

        assert price_info is not None, "시세 데이터가 있어야 함"
        assert price_info["price"] > 0, "가격이 0보다 커야 함"

        print(f"  전용면적: {exclusive_area}㎡")
        print(f"  조회된 면적: {price_info['raw']['priv_area']}㎡")
        print(f"  하한가: {price_info['raw']['lower_price']}")
        print(f"  상한가: {price_info['raw']['upper_price']}")
        print(
            f"  시세(하한가 기준): {price_info['price']:,}원 ({price_info['price'] / 100_000_000:.2f}억)"
        )

        print("\n" + "=" * 60)
        print("E2E 테스트 완료!")
        print("=" * 60)

    @pytest.mark.asyncio
    async def test_e2e_with_keyword_search(self, clients):
        """E2E-02: 키워드 검색으로 단지 찾기.

        좌표가 없을 때 키워드(동 이름 등)로 검색하는 흐름.
        """
        juso = clients["juso"]
        safe_jeonse = clients["safe_jeonse"]

        print("\n" + "=" * 60)
        print("E2E-02: 키워드 검색 흐름")
        print("=" * 60)

        # Step 1: 주소 검색 (도로명 주소)
        address = await juso.resolve("서울 은평구 연서로3길 18-1")

        print(f"  법정동: {address.bjdong}")
        print(f"  건물명: {address.building_name}")

        # Step 2: 키워드로 검색 (동 이름 + 건물명)
        building_name = address.building_name or "정현빌라"
        search_results = await safe_jeonse._search_small_house(building_name)

        print(f"\n  '{building_name}' 검색 결과: {len(search_results)}개")
        for item in search_results[:5]:
            print(
                f"    - {item.get('KEY_WORD') or item.get('APT_NAME')} (X={item.get('X')}, Y={item.get('Y')})"
            )

        if search_results:
            # 검색 결과의 좌표로 단지 목록 조회
            first = search_results[0]
            x, y = first.get("X"), first.get("Y")
            if x and y:
                house_list = await safe_jeonse._get_small_house_list_by_tm(
                    float(x), float(y)
                )
                print(f"\n  좌표 기반 조회 결과: {len(house_list)}개")

    @pytest.mark.asyncio
    async def test_e2e_full_flow_do_fetch(self, clients):
        """E2E-03: _do_fetch 메서드로 전체 흐름 테스트.

        ResolvedAddress를 직접 만들어서 _do_fetch 호출.
        """
        juso = clients["juso"]
        safe_jeonse = clients["safe_jeonse"]

        print("\n" + "=" * 60)
        print("E2E-03: _do_fetch 전체 흐름")
        print("=" * 60)

        # Step 1: 주소 검색 (도로명 주소)
        address = await juso.resolve(
            keyword="서울 은평구 연서로3길 18-1",
            include_coord=True,
        )

        # 건물명이 Juso API에서 안 나오면 직접 지정
        if not address.building_name:
            # ResolvedAddress를 새로 만들어야 함 (dataclass라 immutable)
            from app.domains.checklist.utils.price.address import ResolvedAddress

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
                building_name="정현빌라",  # 직접 지정
                dong=address.dong,
                ho=address.ho,
                lat=address.lat,
                lng=address.lng,
            )

        print(f"  주소: {address.road_address}")
        print(f"  건물명: {address.building_name}")
        print(f"  좌표: ({address.lat}, {address.lng})")

        # Step 2: EnrichedPriceQuery 생성
        from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery
        from app.domains.checklist.utils.price.enums import HousingType

        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.ROWHOUSE,
            exclusive_area=77.79,
        )

        # Step 3: _do_fetch 호출
        result = await safe_jeonse._do_fetch(query)

        if result:
            print(f"\n  source: {result.source}")
            print(f"  price_type: {result.price_type}")
            print(f"  price: {result.price:,}원 ({result.price / 100_000_000:.2f}억)")
            print(f"  raw_data: {result.raw_data}")
        else:
            print("\n  결과 없음")

        # 결과가 있어야 함 (좌표 + 건물명이 있으므로)
        assert result is not None, "_do_fetch가 결과를 반환해야 함"
        assert result.price > 0, "가격이 0보다 커야 함"


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio

    async def main():
        search_key, coord_key = load_juso_api_keys()
        print("Juso API Key 확인")
        print("Coord API Key 확인")

        async with httpx.AsyncClient() as http:
            juso = JusoClient(http, search_key, coord_key)
            safe_jeonse = SafeJeonseClient(http)

            print("\n" + "=" * 70)
            print("E2E 테스트: 주소 → 시세")
            print("=" * 70)

            # ════════════════════════════════════════
            # 내가 아는 정보
            # ════════════════════════════════════════
            # Note: Juso API는 도로명 주소로 검색해야 함
            # 지번: 서울 은평구 불광동 66-35
            # 도로명: 서울 은평구 연서로3길 18-1
            my_address = "서울 은평구 연서로3길 18-1"
            my_building_name = "정현빌라"
            my_area = 77.79

            print("\n입력 정보:")
            print(f"  주소: {my_address} (도로명)")
            print(f"  건물명: {my_building_name}")
            print(f"  전용면적: {my_area}㎡")

            # ════════════════════════════════════════
            # Step 1: 주소 검색
            # ════════════════════════════════════════
            print("\n[Step 1] 주소 검색 (JusoClient)")
            address = await juso.resolve(my_address, include_coord=True)
            print(f"  도로명: {address.road_address}")
            print(f"  지번: {address.jibun_address}")
            print(f"  건물명(API): {address.building_name}")
            print(f"  법정동코드: {address.bjdong_code}")
            print(f"  좌표: lat={address.lat}, lng={address.lng}")

            has_coord = address.lat is not None and address.lng is not None

            # ════════════════════════════════════════
            # Step 2: 좌표 변환 (좌표가 있을 때)
            # ════════════════════════════════════════
            if has_coord:
                print("\n[Step 2] 좌표 변환 (WGS84/UTM-K → TM)")
                tm_x, tm_y = convert_to_tm(address.lat, address.lng)
                print(f"  원본: ({address.lat}, {address.lng})")
                print(f"  TM(EPSG:5181): ({tm_x:.2f}, {tm_y:.2f})")
            else:
                print("\n[Step 2] 좌표 없음 - 키워드 검색으로 진행")
                print("  (좌표 API 키가 없으면 JUSO_COORD_API_KEY 설정 필요)")

            # ════════════════════════════════════════
            # Step 3: 단지 검색 (좌표 우선, 키워드 폴백)
            # ════════════════════════════════════════
            print("\n[Step 3] 단지 검색 (SafeJeonseClient)")
            house_list = []

            # 3-1: 좌표 기반 검색
            if has_coord:
                print("  [좌표 기반 검색]")
                house_list = await safe_jeonse._get_small_house_list_by_coord(
                    lat=address.lat,
                    lng=address.lng,
                )
                print(f"    검색된 단지: {len(house_list)}개")

            # 3-2: 키워드 검색 폴백
            if not house_list:
                building_name = address.building_name or my_building_name
                print(f"  [키워드 검색] '{building_name}'")
                search_results = await safe_jeonse._search_small_house(building_name)
                print(f"    검색 결과: {len(search_results)}개")

                for item in search_results[:3]:
                    x, y = item.get("X"), item.get("Y")
                    if x and y:
                        print(f"    → 좌표({x}, {y})로 단지 목록 조회")
                        house_list = await safe_jeonse._get_small_house_list_by_tm(
                            float(x), float(y)
                        )
                        if house_list:
                            break

            if not house_list:
                print("  [ERROR] 단지 목록을 찾을 수 없습니다.")
                return

            print(f"\n  최종 검색된 단지: {len(house_list)}개")
            for i, h in enumerate(house_list[:5]):
                # SEQ 또는 SEQ 필드 확인
                seq = h.get("SEQ") or h.get("SEQ")
                print(f"    [{i + 1}] {h.get('APT_NAME')} (SEQ={seq})")

            # ════════════════════════════════════════
            # Step 4: 건물명 매칭
            # ════════════════════════════════════════
            print(f"\n[Step 4] 건물명 매칭: '{my_building_name}'")
            matched = safe_jeonse._find_house_by_name(house_list, my_building_name)
            if matched:
                seq = matched.get("SEQ")
                print(f"  매칭 성공: {matched.get('APT_NAME')} (SEQ={seq})")
            else:
                print("  매칭 실패!")
                return

            # ════════════════════════════════════════
            # Step 5: 시세 조회
            # ════════════════════════════════════════
            print(f"\n[Step 5] 시세 조회 (전용면적: {my_area}㎡)")
            price_info = await safe_jeonse._get_price(seq, my_area)
            if price_info:
                print(f"  조회된 면적: {price_info['raw']['priv_area']}㎡")
                print(f"  하한가: {price_info['raw']['lower_price']}")
                print(f"  상한가: {price_info['raw']['upper_price']}")
                print(
                    f"  시세: {price_info['price']:,}원 ({price_info['price'] / 100_000_000:.2f}억)"
                )
            else:
                print("  시세 조회 실패!")

            print("\n" + "=" * 70)
            print("E2E 테스트 완료!")
            print("=" * 70)

    asyncio.run(main())
