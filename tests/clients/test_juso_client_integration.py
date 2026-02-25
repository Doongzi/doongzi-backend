"""JusoClient 통합 테스트.

실제 Juso API를 호출하여 클라이언트 동작을 검증한다.
API 키가 필요하며, 네트워크 환경에서 실행해야 한다.
.env 필요.

실행 방법:
    pytest tests/clients/test_juso_client_integration.py -v -s
    pytest tests/clients/test_juso_client_integration.py -v -s -k "test_resolve"
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

# ────────────────────────────────────────────
# 프로젝트 루트 설정
# ────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ────────────────────────────────────────────
# 의존성 스텁 (실제 모듈이 없을 경우 대비)
# ────────────────────────────────────────────


@dataclass
class ResolvedAddress:
    """주소 해석 결과."""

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


class AddressResolutionError(Exception):
    """주소 해석 실패 예외."""

    def __init__(self, keyword: str, detail: str):
        self.keyword = keyword
        self.detail = detail
        super().__init__(f"주소 해석 실패({keyword}): {detail}")


# 실제 모듈 또는 스텁 등록
PRICE_PKG = "app.domains.checklist.utils.price"

if f"{PRICE_PKG}.address" not in sys.modules:
    from types import ModuleType

    mod = ModuleType(f"{PRICE_PKG}.address")
    mod.ResolvedAddress = ResolvedAddress
    sys.modules[f"{PRICE_PKG}.address"] = mod

if f"{PRICE_PKG}.exceptions" not in sys.modules:
    from types import ModuleType

    mod = ModuleType(f"{PRICE_PKG}.exceptions")
    mod.AddressResolutionError = AddressResolutionError
    sys.modules[f"{PRICE_PKG}.exceptions"] = mod

if f"{PRICE_PKG}.constants" not in sys.modules:
    from types import ModuleType

    mod = ModuleType(f"{PRICE_PKG}.constants")
    mod.JUSO_API_TIMEOUT = 10.0
    sys.modules[f"{PRICE_PKG}.constants"] = mod


# ────────────────────────────────────────────
# API 키 로드
# ────────────────────────────────────────────


def load_api_key() -> str:
    """환경 변수 또는 .env 파일에서 API 키 로드."""
    # 1. 환경 변수 확인
    api_key = os.environ.get("JUSO_API_KEY")
    if api_key:
        return api_key

    # 2. .env 파일 확인 (price 폴더)
    env_path = (
        PROJECT_ROOT / "app" / "domains" / "checklist" / "utils" / "price" / ".env.local"
    )
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("JUSO_API_KEY="):
                return line.split("=", 1)[1].strip()

    # 3. 루트 .env 파일 확인
    root_env = PROJECT_ROOT / ".env.local"
    if root_env.exists():
        for line in root_env.read_text(encoding="utf-8").splitlines():
            if line.startswith("JUSO_API_KEY="):
                return line.split("=", 1)[1].strip()

    pytest.skip("JUSO_API_KEY not found")
    return ""


# ────────────────────────────────────────────
# JusoClient 직접 정의 (import 문제 회피)
# ────────────────────────────────────────────

JUSO_SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
JUSO_COORD_URL = "https://business.juso.go.kr/addrlink/addrCoordApi.do"
JUSO_API_TIMEOUT = 10.0


class JusoClientForTest:
    """테스트용 JusoClient (의존성 없이 독립 실행 가능)."""

    def __init__(self, http_client: httpx.AsyncClient, api_key: str) -> None:
        self.http_client = http_client
        self.api_key = api_key

    async def resolve(
        self,
        keyword: str,
        dong: str | None = None,
        ho: str | None = None,
    ) -> ResolvedAddress:
        search_result = await self._search_address(keyword)
        coord_result = await self._get_coord_info(
            search_result["admCd"],
            search_result["rnMgtSn"],
            search_result["udrtYn"],
            search_result["buldMnnm"],
            search_result["buldSlno"],
        )
        return self._build_resolved_address(search_result, coord_result, dong, ho)

    async def _search_address(self, keyword: str) -> dict:
        params = {
            "confmKey": self.api_key,
            "keyword": keyword,
            "resultType": "json",
            "countPerPage": "1",
            "currentPage": "1",
        }

        resp = await self.http_client.get(
            JUSO_SEARCH_URL,
            params=params,
            timeout=JUSO_API_TIMEOUT,
        )
        resp.raise_for_status()

        data = resp.json()
        results = data.get("results", {})
        common = results.get("common", {})

        error_code = common.get("errorCode", "0")
        if error_code != "0":
            error_msg = common.get("errorMessage", "알 수 없는 오류")
            raise AddressResolutionError(
                keyword, f"Juso API 에러: [{error_code}] {error_msg}"
            )

        juso_list = results.get("juso", [])
        if not juso_list:
            raise AddressResolutionError(keyword, "검색 결과 없음")

        return juso_list[0]

    async def _get_coord_info(
        self,
        adm_cd: str,
        rn_mgt_sn: str,
        udrt_yn: str,
        buld_mnnm: str,
        buld_slno: str,
    ) -> dict:
        params = {
            "confmKey": self.api_key,
            "admCd": adm_cd,
            "rnMgtSn": rn_mgt_sn,
            "udrtYn": udrt_yn,
            "buldMnnm": buld_mnnm,
            "buldSlno": buld_slno,
            "resultType": "json",
        }

        try:
            resp = await self.http_client.get(
                JUSO_COORD_URL,
                params=params,
                timeout=JUSO_API_TIMEOUT,
            )
            resp.raise_for_status()
        except httpx.HTTPError:
            return {}

        data = resp.json()
        results = data.get("results", {})
        juso_list = results.get("juso", [])
        return juso_list[0] if juso_list else {}

    def _build_resolved_address(
        self,
        search: dict,
        coord: dict,
        dong: str | None,
        ho: str | None,
    ) -> ResolvedAddress:
        bjdong_code = search.get("admCd", "")
        sigungu_code = bjdong_code[:5] if len(bjdong_code) >= 5 else ""
        bonbun = search.get("lnbrMnnm", "0")
        bubun = search.get("lnbrSlno", "0")
        is_mountain = "2" if search.get("mtYn", "0") == "1" else "1"
        pnu_code = f"{bjdong_code}{is_mountain}{bonbun.zfill(4)}{bubun.zfill(4)}"

        return ResolvedAddress(
            road_address=search.get("roadAddr", ""),
            jibun_address=search.get("jibunAddr", ""),
            pnu_code=pnu_code,
            bjdong_code=bjdong_code,
            sigungu_code=sigungu_code,
            sido=search.get("siNm", ""),
            sigungu=search.get("sggNm", ""),
            bjdong=search.get("emdNm", ""),
            bonbun=bonbun,
            bubun=bubun,
            building_name=search.get("bdNm") or None,
            dong=dong,
            ho=ho,
        )

    async def health_check(self) -> bool:
        try:
            resp = await self.http_client.get(
                JUSO_SEARCH_URL,
                params={
                    "confmKey": self.api_key,
                    "keyword": "세종특별자치시 한누리대로 411",
                    "resultType": "json",
                    "countPerPage": "1",
                    "currentPage": "1",
                },
                timeout=JUSO_API_TIMEOUT,
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False


# ────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────


@pytest.fixture
def api_key() -> str:
    return load_api_key()


@pytest.fixture
async def juso_client(api_key: str):
    async with httpx.AsyncClient() as http:
        yield JusoClientForTest(http, api_key)


# ────────────────────────────────────────────
# 통합 테스트
# ────────────────────────────────────────────


@pytest.mark.integration
class TestJusoClientIntegration:
    """실제 Juso API 호출 통합 테스트."""

    @pytest.mark.asyncio
    async def test_health_check(self, juso_client):
        """API 가용성 확인."""
        result = await juso_client.health_check()
        print(f"\n[health_check] 결과: {result}")
        assert result is True

    @pytest.mark.asyncio
    async def test_search_address_basic(self, api_key):
        """기본 주소 검색 테스트."""
        async with httpx.AsyncClient() as http:
            client = JusoClientForTest(http, api_key)
            result = await client._search_address("서울 강남구 테헤란로 212")

        print("\n[search_address] 응답:")
        for key, value in result.items():
            print(f"  {key}: {value}")

        assert result["roadAddr"] is not None
        assert "강남구" in result["roadAddr"]

    @pytest.mark.asyncio
    async def test_resolve_apartment(self, juso_client):
        """아파트 주소 resolve 테스트."""
        result = await juso_client.resolve(
            keyword="서울 강남구 삼성로 212",
            dong="101",
            ho="1501",
        )

        print("\n[resolve - 아파트] 결과:")
        print(f"  도로명: {result.road_address}")
        print(f"  지번: {result.jibun_address}")
        print(f"  PNU: {result.pnu_code} (길이: {len(result.pnu_code)})")
        print(f"  법정동코드: {result.bjdong_code}")
        print(f"  시군구코드: {result.sigungu_code}")
        print(f"  시도: {result.sido}")
        print(f"  시군구: {result.sigungu}")
        print(f"  법정동: {result.bjdong}")
        print(f"  본번: {result.bonbun}")
        print(f"  부번: {result.bubun}")
        print(f"  건물명: {result.building_name}")
        print(f"  동/호: {result.dong} / {result.ho}")

        assert result.road_address != ""
        assert len(result.pnu_code) == 19
        assert result.sigungu_code == result.bjdong_code[:5]
        assert result.dong == "101"
        assert result.ho == "1501"

    @pytest.mark.asyncio
    async def test_resolve_officetel(self, juso_client):
        """오피스텔 주소 resolve 테스트."""
        result = await juso_client.resolve(
            keyword="서울 강남구 테헤란로 503",
            dong=None,
            ho="1001",
        )

        print("\n[resolve - 오피스텔] 결과:")
        print(f"  도로명: {result.road_address}")
        print(f"  건물명: {result.building_name}")
        print(f"  PNU: {result.pnu_code}")

        assert result.road_address != ""
        assert len(result.pnu_code) == 19

    @pytest.mark.asyncio
    async def test_resolve_detached_house(self, juso_client):
        """단독주택 주소 resolve 테스트."""
        result = await juso_client.resolve(
            keyword="서울 종로구 삼청로 30",
            dong=None,
            ho=None,
        )

        print("\n[resolve - 단독주택] 결과:")
        print(f"  도로명: {result.road_address}")
        print(f"  지번: {result.jibun_address}")
        print(f"  PNU: {result.pnu_code}")
        print(f"  시도: {result.sido}")
        print(f"  시군구: {result.sigungu}")

        assert result.road_address != ""
        assert "종로구" in result.road_address or "종로구" in result.sigungu

    @pytest.mark.asyncio
    async def test_resolve_with_building_name(self, juso_client):
        """건물명 포함 주소 resolve 테스트."""
        result = await juso_client.resolve(
            keyword="멀티캠퍼스 역삼",
        )

        print("\n[resolve - 건물명 포함] 결과:")
        print(f"  도로명: {result.road_address}")
        print(f"  건물명: {result.building_name}")

        assert result.road_address != ""

    @pytest.mark.asyncio
    async def test_resolve_sejong(self, juso_client):
        """세종시 주소 resolve 테스트 (정부세종청사)."""
        result = await juso_client.resolve(
            keyword="세종특별자치시 한누리대로 411",
        )

        print("\n[resolve - 세종시] 결과:")
        print(f"  도로명: {result.road_address}")
        print(f"  시도: {result.sido}")
        print(f"  PNU: {result.pnu_code}")

        assert result.sido == "세종특별자치시"
        assert len(result.pnu_code) == 19

    @pytest.mark.asyncio
    async def test_resolve_invalid_address(self, juso_client):
        """존재하지 않는 주소 → AddressResolutionError."""
        with pytest.raises(AddressResolutionError, match="검색 결과 없음"):
            await juso_client.resolve("이런주소는존재하지않음12345")

    @pytest.mark.asyncio
    async def test_pnu_code_structure(self, juso_client):
        """PNU 코드 구조 검증 (19자리)."""
        result = await juso_client.resolve("서울 강남구 역삼동 718-2")

        print("\n[PNU 구조 검증]")
        print(f"  전체 PNU: {result.pnu_code}")
        print(f"  법정동코드 (1-10): {result.pnu_code[:10]}")
        print(f"  산여부 (11): {result.pnu_code[10]}")
        print(f"  본번 (12-15): {result.pnu_code[11:15]}")
        print(f"  부번 (16-19): {result.pnu_code[15:19]}")

        # 구조 검증
        assert len(result.pnu_code) == 19
        assert result.pnu_code[:10] == result.bjdong_code
        assert result.pnu_code[10] in ("1", "2")  # 1: 비산, 2: 산
        assert result.pnu_code[11:15] == result.bonbun.zfill(4)
        assert result.pnu_code[15:19] == result.bubun.zfill(4)


@pytest.mark.integration
class TestJusoApiResponseStructure:
    """Juso API 응답 구조 검증 (fixture 업데이트용)."""

    @pytest.mark.asyncio
    async def test_search_api_response_keys(self, api_key):
        """검색 API 응답 키 확인."""
        async with httpx.AsyncClient() as http:
            resp = await http.get(
                JUSO_SEARCH_URL,
                params={
                    "confmKey": api_key,
                    "keyword": "서울 강남구 테헤란로 212",
                    "resultType": "json",
                    "countPerPage": "1",
                    "currentPage": "1",
                },
                timeout=10.0,
            )
            data = resp.json()

        print("\n[검색 API 응답 구조]")
        print(f"  최상위 키: {list(data.keys())}")

        results = data.get("results", {})
        print(f"  results 키: {list(results.keys())}")

        common = results.get("common", {})
        print(f"  common 키: {list(common.keys())}")

        juso_list = results.get("juso", [])
        if juso_list:
            print(f"  juso[0] 키: {list(juso_list[0].keys())}")
            print("\n  juso[0] 상세:")
            for k, v in juso_list[0].items():
                print(f"    {k}: {v}")

        assert "results" in data
        assert "juso" in results

    @pytest.mark.asyncio
    async def test_coord_api_response_keys(self, api_key):
        """좌표 API 응답 키 확인."""
        # 먼저 검색하여 필요한 파라미터 획득
        async with httpx.AsyncClient() as http:
            search_resp = await http.get(
                JUSO_SEARCH_URL,
                params={
                    "confmKey": api_key,
                    "keyword": "서울 강남구 테헤란로 212",
                    "resultType": "json",
                    "countPerPage": "1",
                    "currentPage": "1",
                },
                timeout=10.0,
            )
            search_data = search_resp.json()
            juso = search_data["results"]["juso"][0]

            # 좌표 API 호출
            coord_resp = await http.get(
                JUSO_COORD_URL,
                params={
                    "confmKey": api_key,
                    "admCd": juso["admCd"],
                    "rnMgtSn": juso["rnMgtSn"],
                    "udrtYn": juso["udrtYn"],
                    "buldMnnm": juso["buldMnnm"],
                    "buldSlno": juso["buldSlno"],
                    "resultType": "json",
                },
                timeout=10.0,
            )
            data = coord_resp.json()

        print("\n[좌표 API 응답 구조]")
        print(f"  최상위 키: {list(data.keys())}")

        results = data.get("results", {})
        juso_list = results.get("juso", [])
        if juso_list:
            print(f"  juso[0] 키: {list(juso_list[0].keys())}")
            print("\n  juso[0] 상세:")
            for k, v in juso_list[0].items():
                print(f"    {k}: {v}")


# ────────────────────────────────────────────
# 직접 실행용
# ────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio

    async def main():
        api_key = load_api_key()
        print(f"API Key loaded: {api_key[:10]}...")

        async with httpx.AsyncClient() as http:
            client = JusoClientForTest(http, api_key)

            print("\n" + "=" * 60)
            print("JusoClient 통합 테스트")
            print("=" * 60)

            # 1. Health check
            print("\n[1] Health Check")
            healthy = await client.health_check()
            print(f"  결과: {'OK' if healthy else 'FAIL'}")

            # 2. 아파트 주소
            print("\n[2] 아파트 주소 resolve")
            result = await client.resolve("서울 강남구 삼성로 212", "101", "1501")
            print(f"  도로명: {result.road_address}")
            print(f"  PNU: {result.pnu_code}")

            # 3. 세종시
            print("\n[3] 세종시 주소 resolve")
            result = await client.resolve("세종특별자치시 한누리대로 411")
            print(f"  도로명: {result.road_address}")
            print(f"  시도: {result.sido}")

            print("\n" + "=" * 60)
            print("테스트 완료")
            print("=" * 60)

    asyncio.run(main())
