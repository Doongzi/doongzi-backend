"""연립다세대(기주빌라) Rank 1~3 디버깅 테스트.

각 Rank에서 왜 실패했는지 확인한다.

실행:
    uv run python tests/clients/test_villa_debug.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# Windows cp949 인코딩 문제 방지
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.domains.price.clients.juso_client import JusoClient
from app.domains.price.clients.safe_jeonse_client import SafeJeonseClient, convert_to_tm
from app.domains.price.clients.realtyprice_client_api import RealtyPriceClient
from app.domains.price.clients.real_transaction_client import RealTransactionClient
from app.domains.price.enums import HousingType
from app.domains.price.schemas import EnrichedPriceQuery


def load_api_keys() -> dict[str, str]:
    """환경 변수 또는 .env 파일에서 API 키 로드."""
    keys = {
        "juso": os.environ.get("JUSO_API_KEY", ""),
        "coord": os.environ.get("COORD_API_KEY", ""),
        "rowhouse": os.environ.get("ROW_HOUSE_MARKET_PRICE_API_KEY", ""),
    }

    env_paths = [
        PROJECT_ROOT / ".env.local",
        PROJECT_ROOT / "app" / "domains" / "checklist" / "utils" / "price" / ".env.local",
    ]

    for env_path in env_paths:
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("JUSO_API_KEY=") and not keys["juso"]:
                    keys["juso"] = line.split("=", 1)[1].strip()
                if line.startswith("COORD_API_KEY=") and not keys["coord"]:
                    keys["coord"] = line.split("=", 1)[1].strip()
                if line.startswith("ROW_HOUSE_MARKET_PRICE_API_KEY=") and not keys["rowhouse"]:
                    keys["rowhouse"] = line.split("=", 1)[1].strip()

    if not keys["coord"]:
        keys["coord"] = keys["juso"]

    return keys


async def main():
    keys = load_api_keys()

    if not keys["juso"]:
        print("[ERROR] JUSO_API_KEY not found")
        return

    print("=" * 70)
    print("연립다세대(기주빌라) Rank 1~3 디버깅")
    print("=" * 70)
    print(f"  주소: 서울특별시 성북구 고려대로12길 65-4")
    print(f"  건물명: 기주빌라")
    print(f"  전용면적: 55㎡")
    print()

    async with httpx.AsyncClient(timeout=30.0) as http:
        # ════════════════════════════════════════
        # Step 1: 주소 resolve (좌표 포함)
        # ════════════════════════════════════════
        print("=" * 70)
        print("[Step 1] 주소 검색 (JusoClient)")
        print("=" * 70)

        juso = JusoClient(http, keys["juso"], keys["coord"])

        # 좌표 없이 조회
        address_no_coord = await juso.resolve(
            keyword="서울특별시 성북구 고려대로12길 65-4",
            include_coord=False,
        )
        print(f"  [좌표 없이 조회]")
        print(f"    도로명: {address_no_coord.road_address}")
        print(f"    건물명: {address_no_coord.building_name}")
        print(f"    법정동코드: {address_no_coord.bjdong_code}")
        print(f"    PNU: {address_no_coord.pnu_code}")
        print(f"    좌표: lat={address_no_coord.lat}, lng={address_no_coord.lng}")

        # 좌표 포함 조회
        address_with_coord = await juso.resolve(
            keyword="서울특별시 성북구 고려대로12길 65-4",
            include_coord=True,
        )
        print(f"\n  [좌표 포함 조회]")
        print(f"    좌표: lat={address_with_coord.lat}, lng={address_with_coord.lng}")

        has_coord = address_with_coord.lat is not None and address_with_coord.lng is not None
        if has_coord:
            tm_x, tm_y = convert_to_tm(address_with_coord.lat, address_with_coord.lng)
            print(f"    TM 좌표: x={tm_x:.2f}, y={tm_y:.2f}")
        else:
            print(f"    [WARN] 좌표 없음! COORD_API_KEY 확인 필요")

        # ════════════════════════════════════════
        # Step 2: Rank 1 - RealtyPrice (공동주택 공시가격)
        # ════════════════════════════════════════
        print("\n" + "=" * 70)
        print("[Step 2] Rank 1 - RealtyPrice (공동주택공시가격)")
        print("=" * 70)

        realtyprice = RealtyPriceClient(http)
        query = EnrichedPriceQuery(
            address=address_with_coord,
            housing_type=HousingType.VILLA,
            exclusive_area=55.0,
            dong=None,
            ho="302",
            floor=3,
        )

        print(f"  apt_code: {getattr(query.address, 'apt_code', None)}")
        print(f"  dong_code: {getattr(query.address, 'dong_code', None)}")
        print(f"  ho_code: {getattr(query.address, 'ho_code', None)}")

        try:
            result = await realtyprice.fetch_price(query)
            if result:
                print(f"  ✅ 성공: {result.price:,}원")
            else:
                print(f"  ❌ 실패: apt_code/dong_code/ho_code 없음")
        except Exception as e:
            print(f"  ❌ 에러: {e}")

        # ════════════════════════════════════════
        # Step 3: Rank 2 - SafeJeonse (안심전세 소규모단지)
        # ════════════════════════════════════════
        print("\n" + "=" * 70)
        print("[Step 3] Rank 2 - SafeJeonse (안심전세 소규모단지)")
        print("=" * 70)

        safe_jeonse = SafeJeonseClient(http)

        # 3-1: 좌표 기반 검색
        if has_coord:
            print(f"\n  [좌표 기반 검색] lat={address_with_coord.lat}, lng={address_with_coord.lng}")
            house_list = await safe_jeonse._get_small_house_list_by_coord(
                lat=address_with_coord.lat,
                lng=address_with_coord.lng,
            )
            print(f"    검색된 단지 수: {len(house_list)}")
            for i, h in enumerate(house_list[:5]):
                print(f"      [{i+1}] {h.get('APT_NAME')} (SEQ={h.get('SEQ')})")

        # 3-2: 키워드 검색
        building_name = address_with_coord.building_name or "기주빌라"
        print(f"\n  [키워드 검색] '{building_name}'")
        search_results = await safe_jeonse._search_small_house(building_name)
        print(f"    검색 결과: {len(search_results)}개")
        for i, item in enumerate(search_results[:5]):
            keyword = item.get("KEY_WORD") or item.get("APT_NAME")
            print(f"      [{i+1}] {keyword} (X={item.get('X')}, Y={item.get('Y')})")

        # 3-3: _do_fetch로 전체 흐름 테스트
        print(f"\n  [_do_fetch 전체 흐름]")
        try:
            result = await safe_jeonse._do_fetch(query)
            if result:
                print(f"    ✅ 성공: {result.price:,}원 ({result.price/100_000_000:.2f}억)")
                print(f"       raw_data: {result.raw_data}")
            else:
                print(f"    ❌ 실패: 시세 조회 결과 없음")
        except Exception as e:
            print(f"    ❌ 에러: {e}")

        # ════════════════════════════════════════
        # Step 4: Rank 3 - RealTransaction (실거래가)
        # ════════════════════════════════════════
        print("\n" + "=" * 70)
        print("[Step 4] Rank 3 - RealTransaction (실거래가)")
        print("=" * 70)

        if not keys["rowhouse"]:
            print("  [SKIP] ROW_HOUSE_MARKET_PRICE_API_KEY not found")
        else:
            real_tx = RealTransactionClient(http, api_key=keys["rowhouse"])

            print(f"  시군구코드: {query.address.sigungu_code}")
            print(f"  본번: {query.address.bonbun}")
            print(f"  부번: {query.address.bubun}")
            print(f"  전용면적: {query.exclusive_area}㎡")

            try:
                result = await real_tx.fetch_price(query)
                if result:
                    print(f"  ✅ 성공: {result.price:,}원 ({result.price/100_000_000:.2f}억)")
                    print(f"     raw_data: {result.raw_data}")
                else:
                    print(f"  ❌ 실패: 1년 이내 실거래 내역 없음")
            except Exception as e:
                print(f"  ❌ 에러: {e}")

        # ════════════════════════════════════════
        # 요약
        # ════════════════════════════════════════
        print("\n" + "=" * 70)
        print("[요약]")
        print("=" * 70)
        print(f"  Rank 1 (RealtyPrice): apt_code 없음 → API 구현 필요")
        print(f"  Rank 2 (SafeJeonse): 좌표 {'있음' if has_coord else '없음'} → 테스트 결과 확인")
        print(f"  Rank 3 (RealTransaction): 실거래 유무 확인")


if __name__ == "__main__":
    asyncio.run(main())
