"""건축물대장 조회 엔드투엔드 테스트 스크립트.

카카오 주소 API 응답을 시뮬레이션하여 BuildingLedgerClient를 테스트한다.
"""

import asyncio
import json
import os
import sys

import httpx
from dotenv import find_dotenv, load_dotenv

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

load_dotenv(find_dotenv(".env.local"))

from app.domains.checklist.utils.building_ledger.building_ledger_client import (
    BuildingLedgerClient,
    BuildingLedgerError,
    KakaoAddressInfo,
)

# 카카오 주소 API 응답 시뮬레이션 (강남구 삼성동 159)
TEST_KAKAO_INFO = KakaoAddressInfo(
    b_code="1168010500",       # 법정동코드 10자리
    main_address_no="159",     # 본번
    sub_address_no="0",        # 부번
    mountain_yn="N",           # 산여부
    road_address="서울특별시 강남구 봉은사로 524",  # 표시용
)


async def main() -> None:
    """카카오 주소 정보 → 건축물대장 API 호출 후 응답을 출력한다."""
    service_key = os.getenv("BUILDING_REGISTER_SERVICE_KEY")

    if not service_key:
        print("환경변수 누락: BUILDING_REGISTER_SERVICE_KEY")
        return

    async with httpx.AsyncClient() as client:
        ledger_client = BuildingLedgerClient(
            http_client=client,
            service_key=service_key,
        )

        try:
            result = await ledger_client.fetch(TEST_KAKAO_INFO)

            parsed = BuildingLedgerClient.parse_for_llm(result)
            print("=" * 60)
            print(f"[LLM 전달용 파싱 결과] {TEST_KAKAO_INFO.road_address}")
            print("=" * 60)
            print(json.dumps(parsed, indent=2, ensure_ascii=False))
        except BuildingLedgerError as e:
            print(f"오류: {e}")


asyncio.run(main())
