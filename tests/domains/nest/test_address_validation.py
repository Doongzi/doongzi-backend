from __future__ import annotations

import httpx
import pytest

from app.domains.nest.exceptions import (
    NestAddressDetailValidationException,
    NestAddressValidationException,
)
from app.domains.nest.schemas import DaumPostcodeAddressPayload
from app.domains.nest.utils.address_validation import NestJusoAddressValidator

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
        """동/층/호 데이터가 있는 건물에서 정확한 상세주소 입력 시 정규화하여 반환한다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response([]),
            floorho_payload=_detail_response(
                [{"dongNm": "", "floorNm": "2층", "hoNm": "201호"}]
            ),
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
        assert result.address_detail == "2층 201호"
        assert result.full_address == f"{ROAD_ADDR_DOBONG} 2층 201호"
        assert result.detail_validated is True
        assert result.floor == "2층"
        assert result.ho == "201호"

    @pytest.mark.asyncio
    async def test_dong_and_ho_normalizes_together(self) -> None:
        """동 + 호 입력 시 동/층/호를 모두 정규화하여 반환한다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "", "hoNm": ""}]
            ),
            floorho_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "2층", "hoNm": "201호"}]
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
        assert result.dong == "A동"
        assert result.floor == "2층"
        assert result.ho == "201호"
        assert result.address_detail == "A동 2층 201호"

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

    @pytest.mark.asyncio
    async def test_single_dong_auto_selected(self) -> None:
        """동이 하나뿐인 건물에서 동 미입력 시 자동 선택된다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "", "hoNm": ""}]
            ),
            floorho_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "3층", "hoNm": "301호"}]
            ),
        )

        try:
            result = await _make_validator(http_client).validate(
                selected_address=_dobong_address(),
                address_detail="301호",
            )
        finally:
            await http_client.aclose()

        assert result.detail_validated is True
        assert result.dong == "A동"
        assert result.ho == "301호"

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
    async def test_no_detail_data_building_rejects_detail_input(self) -> None:
        """상세주소 데이터가 없는 건물에 상세주소를 입력하면 400 에러를 반환한다."""
        http_client = _make_http_client(
            search_payload=_gangnam_search(),
            dong_payload=_detail_response([]),
            floorho_payload=_detail_response([]),
        )

        try:
            with pytest.raises(
                NestAddressDetailValidationException,
                match="등록된 상세 주소.*정보가 없습니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_gangnam_address(),
                    address_detail="3층 안내데스크 옆",
                )
        finally:
            await http_client.aclose()

    # ── 실패 케이스: 상세주소 데이터 있는 건물 ──

    @pytest.mark.asyncio
    async def test_detail_data_building_rejects_missing_detail(self) -> None:
        """상세주소 데이터가 있는 건물에서 상세주소 미입력 시 400 에러를 반환한다."""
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
    async def test_rejects_nonexistent_ho(self) -> None:
        """존재하지 않는 호수 입력 시 400 에러를 반환한다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response([]),
            floorho_payload=_detail_response(
                [{"dongNm": "", "floorNm": "2층", "hoNm": "201호"}]
            ),
        )

        try:
            with pytest.raises(
                NestAddressDetailValidationException,
                match="층/호 정보가 행정안전부 상세 주소 결과에 존재하지 않습니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_dobong_address(),
                    address_detail="378946239478호",
                )
        finally:
            await http_client.aclose()

    @pytest.mark.asyncio
    async def test_rejects_dong_when_building_has_no_dong_data(self) -> None:
        """동 데이터가 없는 건물에 동을 입력하면 400 에러를 반환한다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response([]),
            floorho_payload=_detail_response(
                [{"dongNm": "", "floorNm": "2층", "hoNm": "201호"}]
            ),
        )

        try:
            with pytest.raises(
                NestAddressDetailValidationException,
                match="등록된 동 정보가 없습니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_dobong_address(),
                    address_detail="A동 201호",
                )
        finally:
            await http_client.aclose()

    @pytest.mark.asyncio
    async def test_rejects_wrong_dong(self) -> None:
        """존재하지 않는 동 입력 시 400 에러를 반환한다."""
        http_client = _make_http_client(
            search_payload=_dobong_search(),
            dong_payload=_detail_response(
                [{"dongNm": "A동", "floorNm": "", "hoNm": ""}]
            ),
        )

        try:
            with pytest.raises(
                NestAddressDetailValidationException,
                match="입력한 동 정보가 행정안전부 상세 주소 결과에 존재하지 않습니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_dobong_address(),
                    address_detail="Z동 201호",
                )
        finally:
            await http_client.aclose()

    @pytest.mark.asyncio
    async def test_rejects_multiple_dongs_without_dong_input(self) -> None:
        """여러 동이 있는 건물에서 동 미입력 시 400 에러를 반환한다."""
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
            with pytest.raises(
                NestAddressDetailValidationException,
                match="여러 동이 존재합니다",
            ):
                await _make_validator(http_client).validate(
                    selected_address=_dobong_address(),
                    address_detail="201호",
                )
        finally:
            await http_client.aclose()
