"""분양가격 클라이언트 통합 테스트 (HUG 분양이력정보 API).

실제 HUG(주택도시보증공사) 분양이력정보 Open API를 호출하여 분양가격을 조회한다.

사용법:
    # pytest 실행 (API 키 환경변수 필요)
    uv run pytest tests/clients/test_presale_client_integration.py -m integration -v -s

설계 원칙:
    1. 테스트/실행 로직 분리: CLI 진입점 없이 순수 pytest 테스트만 포함
       - pytest 실행 시 부수 효과(side-effect) 방지
       - 테스트 코드의 단일 책임 원칙 준수
    2. sys.path 수동 수정 지양: uv run으로 PYTHONPATH 자동 설정
       - 로컬 환경 의존성 제거
       - pyproject.toml 기반 패키지 관리 활용
    3. Assertion 강화: 단순 출력이 아닌 타입/값 검증
       - 데이터 구조 검증 (필수 필드 존재 확인)
       - 값 범위 검증 (price > 0 등)
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from app.domains.checklist.utils.price.clients.presale_client import (
    PresaleClient,
)
from tests.clients.conftest import (
    EnrichedPriceQuery,
    HousingType,
    ResolvedAddress,
)

# .env.local에서 환경변수 로드
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(_PROJECT_ROOT / ".env.local")


@pytest.fixture
def api_key() -> str:
    """API 키를 반환하거나 테스트를 건너뛴다."""
    key = os.environ.get("KHUG_PRESALE_API_KEY", "")
    if not key:
        pytest.skip("KHUG_PRESALE_API_KEY 환경변수가 설정되지 않음")
    return key


@pytest.mark.integration
class TestPresaleIntegration:
    """실제 HUG 분양이력정보 API를 호출하는 통합 테스트."""

    @pytest.mark.asyncio
    async def test_health_check_live(self, api_key: str):
        """HUG API가 실제로 응답하는지 확인."""
        async with httpx.AsyncClient() as http:
            client = PresaleClient(http, api_key=api_key)
            result = await client.health_check()

            assert isinstance(result, bool)
            assert result is True, "HUG 분양이력정보 API에 접근할 수 없습니다"

    @pytest.mark.asyncio
    async def test_fetch_presale_list_live(self, api_key: str):
        """실제 지역코드로 분양 이력 조회."""
        async with httpx.AsyncClient() as http:
            client = PresaleClient(http, api_key=api_key)

            # 서울 2024년 조회
            result = await client._fetch_presale_list("01", "2024")

            # 결과 타입 검증
            assert result is None or isinstance(result, list)

            # 데이터가 있을 경우 구조 검증
            if result:
                # --- 임시 출력 코드 시작 ---
                print("\n\n=== [실제 HUG 분양 데이터 예시] ===")
                for item in result[:3]:
                    silt_pwn = int(item.get("SILT_PWN", "0").replace(",", ""))
                    tot_hoco = int(item.get("TOT_HOCO", "1").replace(",", ""))
                    per_unit = silt_pwn / tot_hoco if tot_hoco > 0 else 0
                    print(
                        f"지역: {item.get('AREA_DTL_DCD_NM')}, "
                        f"사업명: {item.get('BSU_NM')}, "
                        f"총액: {silt_pwn:,}만원, "
                        f"세대수: {tot_hoco}, "
                        f"세대당: {per_unit:,.0f}만원({per_unit / 10000:.1f}억)"
                    )
                print("===================================\n")
                # --- 임시 출력 코드 끝 ---

                assert len(result) > 0
                first_item = result[0]
                assert isinstance(first_item, dict)
                # 필수 필드 존재 확인
                assert "BSU_NM" in first_item  # 사업명
                assert "SILT_PWN" in first_item  # 분양가

    @pytest.mark.asyncio
    async def test_full_fetch_live(self, api_key: str):
        """실제 시군구코드로 분양가 전체 흐름 테스트."""
        address = ResolvedAddress(
            road_address="서울특별시 강남구",
            sigungu_code="11680",
            sigungu="강남구",
            building_name="",  # 건물명 없이 테스트
        )
        query = EnrichedPriceQuery(
            address=address,
            housing_type=HousingType.APARTMENT,
            exclusive_area=84.0,
        )

        async with httpx.AsyncClient() as http:
            client = PresaleClient(http, api_key=api_key)
            result = await client.fetch_price(query)

            # 결과가 있을 경우 필드 타입 및 값 검증
            if result:
                assert hasattr(result, "source")
                assert hasattr(result, "price")
                assert hasattr(result, "price_type")
                assert hasattr(result, "raw_data")

                assert isinstance(result.price, (int, float))
                assert result.price > 0, "분양가는 0보다 커야 합니다"
                assert result.source != "", "source는 비어있으면 안됩니다"
            # 건물명 미지정 시 결과가 없을 수 있음 (정상 케이스)
