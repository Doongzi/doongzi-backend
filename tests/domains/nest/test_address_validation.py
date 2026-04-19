from __future__ import annotations

import httpx
import pytest

from app.domains.nest.exceptions import (
    NestAddressDetailValidationException,
    NestAddressValidationException,
)
from app.domains.nest.schemas import DaumPostcodeAddressPayload
from app.domains.nest.utils.address_validation import (
    NestJusoAddressValidator,
    parse_detail_address,
)

ROAD_ADDR_DOBONG = "서울특별시 도봉구 마들로 696"
JIBUN_ADDR_DOBONG = "서울특별시 도봉구 방학동 720-33"
ROAD_ADDR_GANGNAM = "서울특별시 강남구 테헤란로 427"
JIBUN_ADDR_GANGNAM = "서울특별시 강남구 삼성동 143-40 위워크타워"


def _search_response(
    *,
    road_address: str,
    jibun_address: str,
    zonecode: str,
    building_name: str,
) -> dict:
    return {
        "results": {
            "common": {
                "errorCode": "0",
                "errorMessage": "Success",
                "totalCount": "1",
            },
            "juso": [
                {
                    "roadAddr": road_address,
                    "roadAddrPart1": road_address,
                    "jibunAddr": jibun_address,
                    "zipNo": zonecode,
                    "admCd": "1168010500",
                    "rnMgtSn": "116803122010",
                    "udrtYn": "0",
                    "buldMnnm": "427",
                    "buldSlno": "0",
                    "bdMgtSn": "1168010500101430040016984",
                    "bdNm": building_name,
                }
            ],
        }
    }


def _detail_response(items: list[dict]) -> dict:
    return {
        "results": {
            "common": {
                "errorCode": "0",
                "errorMessage": "Success",
                "totalCount": str(len(items)),
            },
            "juso": items,
        }
    }


def _make_http_client(
    *,
    search_payload: dict,
    dong_payload: dict | None = None,
    floorho_payload: dict | None = None,
) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "addrLinkApi" in url:
            return httpx.Response(200, json=search_payload)
        if "addrDetailApi" in url:
            search_type = request.url.params.get("searchType")
            if search_type == "dong":
                return httpx.Response(200, json=dong_payload or _detail_response([]))
            if search_type == "floorho":
                return httpx.Response(200, json=floorho_payload or _detail_response([]))
        return httpx.Response(404, json={})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _dobong_search() -> dict:
    return _search_response(
        road_address=ROAD_ADDR_DOBONG,
        jibun_address=JIBUN_ADDR_DOBONG,
        zonecode="01327",
        building_name="",
    )


def _gangnam_search() -> dict:
    return _search_response(
        road_address=ROAD_ADDR_GANGNAM,
        jibun_address=JIBUN_ADDR_GANGNAM,
        zonecode="06159",
        building_name="위워크타워",
    )


def _dobong_address(**overrides: str) -> DaumPostcodeAddressPayload:
    data = {
        "address": ROAD_ADDR_DOBONG,
        "addressType": "R",
        "zonecode": "01327",
        "roadAddress": ROAD_ADDR_DOBONG,
    }
    data.update(overrides)
    return DaumPostcodeAddressPayload.model_validate(data)


def _gangnam_address(**overrides: str) -> DaumPostcodeAddressPayload:
    data = {
        "address": ROAD_ADDR_GANGNAM,
        "addressType": "R",
        "zonecode": "06159",
        "roadAddress": ROAD_ADDR_GANGNAM,
    }
    data.update(overrides)
    return DaumPostcodeAddressPayload.model_validate(data)


def _make_validator(http_client: httpx.AsyncClient) -> NestJusoAddressValidator:
    return NestJusoAddressValidator(
        http_client=http_client,
        search_api_key="search-key",
        detail_api_key="detail-key",
    )


class TestNestJusoAddressValidator:
    """행안부 도로명주소 API 기반 주소 검증 단위 테스트."""

    # ── 성공 케이스 ──

    @pytest.mark.asyncio
    async def test_structured_detail_normalizes_and_validates(self) -> None:
        """동 데이터가 없는 건물에서 호 입력 시 파싱 후 원본 detail 을 그대로 유지한다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response([]),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_dobong_address(),
                address_detail="201호",
            )
        finally:
            await http_client.aclose()

        assert result.road_address == ROAD_ADDR_DOBONG
        assert result.zonecode == "01327"
        assert result.address_detail == "201호"
        assert result.full_address == f"{ROAD_ADDR_DOBONG} 201호"
        assert result.detail_validated is True
        assert result.floor is None
        assert result.ho == "201"

    @pytest.mark.asyncio
    async def test_dong_and_ho_normalizes_together(self) -> None:
        """동 + 호 입력은 JUSO 교차검증 없이 파싱 결과가 그대로 반환된다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "", "hoNm": ""}]
            ),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_dobong_address(),
                address_detail="A동 201호",
            )
        finally:
            await http_client.aclose()

        assert result.detail_validated is True
        # dong 은 ledger dongNm 원본을 그대로 보존 (_normalize_dong_ho 가 suffix 를
        # 제거하므로 매칭 결과는 "A" 와 동일, round-trip 안정성만 확보)
        assert result.dong == "A동"
        assert result.floor is None
        assert result.ho == "201"
        assert result.address_detail == "A동 201호"

    @pytest.mark.asyncio
    async def test_no_detail_data_building_passes_without_detail(self) -> None:
        """상세주소 데이터가 없는 건물(단독주택 등)은 상세주소 없이 통과한다."""
        http_client = _make_http_client(
            search_payload=_gangnam_search(),
            dong_payload=_detail_response([]),
            floorho_payload=_detail_response([]),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_gangnam_address(),
                address_detail=None,
            )
        finally:
            await http_client.aclose()

        assert result.road_address == ROAD_ADDR_GANGNAM
        assert result.address_detail is None
        assert result.detail_validated is True
        assert result.dong is None
        assert result.floor is None
        assert result.ho is None

    # ── 실패 케이스: 도로명 검증 ──

    @pytest.mark.asyncio
    async def test_rejects_zonecode_mismatch(self) -> None:
        """우편번호가 불일치하면 400 에러를 반환한다."""
        http_client = _make_http_client(search_payload=_dobong_search())

        try:
            with pytest.raises(
                NestAddressValidationException,
                match="우편번호가 행정안전부 검색 결과와 일치하지 않습니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_dobong_address(zonecode="99999"),
                    address_detail="201호",
                )
        finally:
            await http_client.aclose()

    # ── 실패 케이스: 상세주소 데이터 없는 건물 ──

    @pytest.mark.asyncio
    async def test_no_dong_data_building_accepts_parseable_detail(self) -> None:
        """동 데이터가 없는 건물에서 파싱 가능한 상세주소 입력 시 통과한다."""
        http_client = _make_http_client(
            search_payload=_gangnam_search(),
            dong_payload=_detail_response([]),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_gangnam_address(),
                address_detail="3층",
            )
        finally:
            await http_client.aclose()

        assert result.detail_validated is True
        assert result.floor == "3"
        assert result.dong is None
        assert result.ho is None

    # ── 실패 케이스: 상세주소 데이터 있는 건물 ──

    @pytest.mark.asyncio
    async def test_detail_data_building_rejects_missing_detail(self) -> None:
        """집합건물(available_dongs non-empty)에서 상세주소 미입력 시 400 에러."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "", "hoNm": ""}]
            ),
        )

        try:
            with pytest.raises(
                NestAddressDetailValidationException,
                match="상세 주소.*입력이 필요합니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_dobong_address(),
                    address_detail=None,
                )
        finally:
            await http_client.aclose()

    @pytest.mark.asyncio
    async def test_detail_data_building_rejects_freeform_text(self) -> None:
        """상세주소 데이터가 있는 건물에서 동/층/호를 인식할 수 없는 입력은 400 에러."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "", "hoNm": ""}]
            ),
        )

        try:
            with pytest.raises(
                NestAddressDetailValidationException,
                match="동, 층, 호를 인식할 수 없습니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_dobong_address(),
                    address_detail="안내데스크 옆",
                )
        finally:
            await http_client.aclose()

    @pytest.mark.asyncio
    async def test_accepts_any_ho_without_juso_verification(self) -> None:
        """층/호 검증이 제거되어 어떤 호수 입력이든 통과한다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response([]),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_dobong_address(),
                address_detail="378946239478호",
            )
        finally:
            await http_client.aclose()

        assert result.detail_validated is True
        assert result.ho == "378946239478"

    # ── dong 게이트 제거 회귀 방지 ──

    @pytest.mark.asyncio
    async def test_multi_dong_building_passes_ho_only_input(self) -> None:
        """여러 동이 있는 건물에서 dong 없이 ho 만 입력해도 게이트 통과한다.

        이전 동작: NestAddressDetailValidationException("상세 주소에 동 정보를 포함해 주세요").
        새 동작: dong=None 으로 통과 → 후속 건축물대장 매칭에서 dong_candidates 반환 담당.
        """
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [
                    {"dongNm": "A동", "floorNm": "", "hoNm": ""},
                    {"dongNm": "B동", "floorNm": "", "hoNm": ""},
                ]
            ),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_dobong_address(),
                address_detail="101호",
            )
        finally:
            await http_client.aclose()

        assert result.detail_validated is True
        assert result.dong is None
        assert result.ho == "101"
        assert result.address_detail == "101호"

    @pytest.mark.asyncio
    async def test_passes_unknown_dong_without_validation(self) -> None:
        """JUSO 에 없는 dong 입력도 교차검증 없이 파싱 결과로 통과한다.

        이전 동작: NestAddressDetailValidationException("입력한 동 정보가 ... 존재하지 않습니다").
        새 동작: 파싱된 "자유형식" 이 그대로 반환, 오기 책임은 건축물대장 매칭 단계로.
        """
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "", "hoNm": ""}]
            ),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_dobong_address(),
                address_detail="자유형식동 101호",
            )
        finally:
            await http_client.aclose()

        assert result.detail_validated is True
        # dong 은 층/호 앵커 앞 토큰을 통째로 반환 (ledger dongNm round-trip 용)
        assert result.dong == "자유형식동"
        assert result.ho == "101"
        assert result.address_detail == "자유형식동 101호"

    @pytest.mark.asyncio
    async def test_does_not_auto_select_single_dong(self) -> None:
        """단일 dong 건물이어도 dong 미입력 시 자동 선택하지 않는다.

        이전 동작: 단일 dong 이어도 dong 필수였으므로 400.
        새 동작: dong=None 통과. 자동 선택은 이후 건축물대장 단일 매칭이 담당.
        """
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "가동", "floorNm": "", "hoNm": ""}]
            ),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_dobong_address(),
                address_detail="101호",
            )
        finally:
            await http_client.aclose()

        assert result.detail_validated is True
        assert result.dong is None
        assert result.ho == "101"


class TestParseDetailAddress:
    """parse_detail_address 의 dong 파싱 round-trip 동작 검증.

    핵심: _match_exclusive_use_items 가 반환한 ledger dongNm (예: "가동",
    "101동", "현대그린아파트") 을 resolve_nest_exclusive_area 가 address_detail
    에 써넣은 뒤, 이후 같은 detail 을 재파싱할 때 dongNm 이 그대로 복원돼야
    동일한 picker 를 다시 보여주지 않는다.
    """

    def test_hangul_dong_with_suffix(self) -> None:
        """'가동' 처럼 한글 + '동' 접미사 케이스."""
        parsed = parse_detail_address("가동 101호")
        assert parsed.dong == "가동"
        assert parsed.ho == "101"

    def test_numeric_dong_with_suffix(self) -> None:
        """'101동' 처럼 숫자 + '동' 접미사 케이스."""
        parsed = parse_detail_address("101동 2층 101호")
        assert parsed.dong == "101동"
        assert parsed.floor == "2"
        assert parsed.ho == "101"

    def test_non_dong_suffix_round_trip(self) -> None:
        """ledger dongNm 이 '동' 으로 끝나지 않아도 층/호 앞 토큰을 dong 으로 회수.

        회귀 방지: 이전에는 `\\s*동` 리터럴 요구 때문에 '현대그린아파트' 같은
        dongNm 이 재파싱되지 않아 resolve-area 호출 시 picker 가 다시 떴다.
        """
        parsed = parse_detail_address("현대그린아파트 2층 101호")
        assert parsed.dong == "현대그린아파트"
        assert parsed.floor == "2"
        assert parsed.ho == "101"

    def test_no_dong_prefix_returns_none(self) -> None:
        """층/호 만 있는 detail 은 dong 이 None."""
        parsed = parse_detail_address("2층 101호")
        assert parsed.dong is None
        assert parsed.floor == "2"
        assert parsed.ho == "101"

    def test_ho_only_returns_none_dong(self) -> None:
        """호 만 있는 detail 도 dong 이 None."""
        parsed = parse_detail_address("101호")
        assert parsed.dong is None
        assert parsed.ho == "101"

    def test_dong_with_basement_korean_floor(self) -> None:
        """'지하N층' 앞에서도 dong 이 파싱된다.

        회귀 방지: lookahead가 `\\d+` 만 받아 '지하1층' 앞 dong 이 유실됐다.
        """
        parsed = parse_detail_address("A동 지하1층 101호")
        assert parsed.dong == "A동"
        assert parsed.floor == "지하1"
        assert parsed.ho == "101"

    def test_dong_with_basement_b_floor(self) -> None:
        """'BN층' 앞에서도 dong 이 파싱된다 (회귀 방지)."""
        parsed = parse_detail_address("A동 B1층 101호")
        assert parsed.dong == "A동"
        assert parsed.floor == "B1"
        assert parsed.ho == "101"
