"""building_ledger.py 핵심 함수 단위 테스트.

외부 API 호출은 모킹하고, 순수 로직(층 파싱, 후보 매핑, 판정 분기)을 검증한다.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.domains.nest.utils.address_validation import ValidatedNestAddress
from app.domains.nest.utils.building_ledger import (
    LedgerAddressParams,
    REASON_FLOOR_NOT_FOUND,
    REASON_LEDGER_LOOKUP_NO_RESULT,
    REASON_MULTIPLE_RESIDENTIAL_CANDIDATES,
    REASON_NO_FLOOR_INFO,
    REASON_NO_RESIDENTIAL_CANDIDATE,
    REASON_SINGLE_RESIDENTIAL_MATCH,
    REASON_TITLE_NON_RESIDENTIAL,
    REASON_TITLE_SINGLE_MATCH,
    _match_exclusive_use_items,
    _normalize_dong_ho,
    _normalize_ho_nm,
    _normalize_road_address,
    build_ledger_address_params,
    extract_floor_no_from_validated_address,
    fetch_exclusive_area,
    find_fallback_address_params,
    map_floor_item_to_property_candidate,
    resolve_property_type_from_floor_items,
    resolve_property_type_from_validated_address,
    select_matching_floor_items,
)
from app.core.exceptions import InternalServerErrorException
from app.models.enums import PropertyTypeEnum


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------


def _make_validated_address(**overrides) -> ValidatedNestAddress:
    """테스트용 ValidatedNestAddress 생성."""
    defaults = {
        "road_address": "서울특별시 강남구 테헤란로 123",
        "jibun_address": "서울특별시 강남구 역삼동 123-45",
        "zonecode": "06236",
        "building_name": "테스트빌딩",
        "address_detail": "3층 301호",
        "full_address": "서울특별시 강남구 테헤란로 123 3층 301호",
        "detail_validated": True,
        "dong": None,
        "floor": "3",
        "ho": "301",
        "adm_cd": "1168010500",
        "rn_mgt_sn": "116803122010",
        "udrt_yn": "0",
        "buld_mnnm": "123",
        "buld_slno": "0",
        "lnbr_mnnm": "123",
        "lnbr_slno": "45",
        "mt_yn": "0",
        "bd_mgt_sn": "1168010500101230045",
    }
    defaults.update(overrides)
    return ValidatedNestAddress(**defaults)


def _make_floor_item(
    *,
    flr_no: int = 3,
    flr_gb: str = "지상",
    main_purps: str = "공동주택",
    etc_purps: str = "아파트",
) -> dict:
    """테스트용 층별개요 item dict 생성."""
    return {
        "flrNo": flr_no,
        "flrGbCdNm": flr_gb,
        "mainPurpsCdNm": main_purps,
        "etcPurps": etc_purps,
    }


def _wrap_api_response(items: list[dict]) -> dict:
    """건축물대장 API 응답 형식으로 감싼다."""
    return {
        "response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {
                "items": {"item": items if len(items) != 1 else items[0]},
                "totalCount": len(items),
            },
        }
    }


def _empty_api_response() -> dict:
    return {
        "response": {
            "header": {"resultCode": "00"},
            "body": {"items": {}, "totalCount": 0},
        }
    }


# ===========================================================================
# build_ledger_address_params
# ===========================================================================


class TestBuildLedgerAddressParams:
    def test_extracts_correct_fields(self):
        addr = _make_validated_address(
            adm_cd="1168010500",
            lnbr_mnnm="123",
            lnbr_slno="45",
            mt_yn="0",
        )
        params = build_ledger_address_params(addr)

        assert params.b_code == "1168010500"
        assert params.main_address_no == "123"
        assert params.sub_address_no == "45"
        assert params.mountain_yn == "0"
        assert params.road_address == addr.road_address


# ===========================================================================
# extract_floor_no_from_validated_address
# ===========================================================================


class TestExtractFloorNo:
    @pytest.mark.parametrize(
        ("floor_str", "expected"),
        [
            ("3", 3),
            ("12", 12),
            ("1", 1),
            ("B1", -1),
            ("B2", -2),
            ("지하1", -1),
            ("지하3", -3),
        ],
    )
    def test_valid_floor_formats(self, floor_str: str, expected: int):
        addr = _make_validated_address(floor=floor_str)
        assert extract_floor_no_from_validated_address(addr) == expected

    @pytest.mark.parametrize("floor_str", [None, "", "  "])
    def test_empty_or_none_falls_back_to_ho(self, floor_str: str | None):
        addr = _make_validated_address(floor=floor_str, ho="301")
        assert extract_floor_no_from_validated_address(addr) == 3

    @pytest.mark.parametrize("floor_str", [None, "", "  "])
    def test_empty_floor_and_no_ho_returns_none(self, floor_str: str | None):
        addr = _make_validated_address(floor=floor_str, ho=None)
        assert extract_floor_no_from_validated_address(addr) is None

    def test_unrecognized_format_falls_back_to_ho(self):
        addr = _make_validated_address(floor="옥탑", ho="1203")
        assert extract_floor_no_from_validated_address(addr) == 12

    def test_unrecognized_format_no_ho_returns_none(self):
        addr = _make_validated_address(floor="옥탑", ho=None)
        assert extract_floor_no_from_validated_address(addr) is None

    # --- 호수 기반 층 추론 ---
    @pytest.mark.parametrize(
        ("ho", "expected"),
        [
            ("101", 1),
            ("301호", 3),
            ("903", 9),
            ("1203", 12),
            ("1501호", 15),
        ],
    )
    def test_infer_floor_from_ho(self, ho: str, expected: int):
        addr = _make_validated_address(floor=None, ho=ho)
        assert extract_floor_no_from_validated_address(addr) == expected

    @pytest.mark.parametrize("ho", ["01", "5", "10203", None, ""])
    def test_infer_floor_skips_non_3_4_digit_ho(self, ho: str | None):
        addr = _make_validated_address(floor=None, ho=ho)
        assert extract_floor_no_from_validated_address(addr) is None

    def test_infer_floor_skips_zero_floor(self):
        """011호 → 0층 → None."""
        addr = _make_validated_address(floor=None, ho="011")
        assert extract_floor_no_from_validated_address(addr) is None


# ===========================================================================
# select_matching_floor_items
# ===========================================================================


class TestSelectMatchingFloorItems:
    def test_matches_ground_floor(self):
        items = [
            _make_floor_item(flr_no=1, flr_gb="지상"),
            _make_floor_item(flr_no=2, flr_gb="지상"),
            _make_floor_item(flr_no=3, flr_gb="지상"),
        ]
        raw = _wrap_api_response(items)
        matched = select_matching_floor_items(raw, floor_no=2)

        assert len(matched) == 1
        assert matched[0]["flrNo"] == 2

    def test_matches_basement_floor(self):
        items = [
            _make_floor_item(flr_no=1, flr_gb="지하"),
            _make_floor_item(flr_no=2, flr_gb="지하"),
            _make_floor_item(flr_no=3, flr_gb="지상"),
        ]
        raw = _wrap_api_response(items)
        matched = select_matching_floor_items(raw, floor_no=-1)

        assert len(matched) == 1
        assert matched[0]["flrGbCdNm"] == "지하"

    def test_same_number_different_group_excluded(self):
        """지상 3층과 지하 3층이 모두 있을 때, 지상만 매칭."""
        items = [
            _make_floor_item(flr_no=3, flr_gb="지상", main_purps="아파트"),
            _make_floor_item(flr_no=3, flr_gb="지하", main_purps="주차장"),
        ]
        raw = _wrap_api_response(items)
        matched = select_matching_floor_items(raw, floor_no=3)

        assert len(matched) == 1
        assert matched[0]["mainPurpsCdNm"] == "아파트"

    def test_no_match_returns_empty(self):
        items = [_make_floor_item(flr_no=1, flr_gb="지상")]
        raw = _wrap_api_response(items)

        assert select_matching_floor_items(raw, floor_no=5) == []

    def test_empty_response_returns_empty(self):
        assert select_matching_floor_items(_empty_api_response(), floor_no=1) == []

    def test_multiple_items_on_same_floor(self):
        """같은 층에 여러 용도가 있을 때 전부 반환."""
        items = [
            _make_floor_item(flr_no=5, flr_gb="지상", main_purps="공동주택"),
            _make_floor_item(flr_no=5, flr_gb="지상", main_purps="업무시설"),
        ]
        raw = _wrap_api_response(items)
        matched = select_matching_floor_items(raw, floor_no=5)

        assert len(matched) == 2


# ===========================================================================
# map_floor_item_to_property_candidate
# ===========================================================================


class TestMapFloorItemToPropertyCandidate:
    @pytest.mark.parametrize(
        ("main_purps", "etc_purps", "expected"),
        [
            ("업무시설", "오피스텔", PropertyTypeEnum.OFFICETEL),
            ("오피스텔", "", PropertyTypeEnum.OFFICETEL),
            ("단독주택", "다가구주택", PropertyTypeEnum.DAGAGU),
            ("단독주택", "다가구", PropertyTypeEnum.DAGAGU),
            ("단독주택", "", PropertyTypeEnum.DETACHED),
            ("단독주택", "주택", PropertyTypeEnum.DETACHED),
            ("공동주택", "아파트", PropertyTypeEnum.APARTMENT),
            ("공동주택", "다세대주택", PropertyTypeEnum.VILLA),
            ("공동주택", "연립주택", PropertyTypeEnum.VILLA),
            ("공동주택", "도시형생활주택", PropertyTypeEnum.VILLA),
        ],
    )
    def test_keyword_mapping(
        self, main_purps: str, etc_purps: str, expected: PropertyTypeEnum
    ):
        item = _make_floor_item(main_purps=main_purps, etc_purps=etc_purps)
        assert map_floor_item_to_property_candidate(item) == expected

    def test_non_residential_returns_none(self):
        item = _make_floor_item(main_purps="판매시설", etc_purps="대형마트")
        assert map_floor_item_to_property_candidate(item) is None

    def test_officetel_takes_precedence(self):
        """etcPurps에 오피스텔+다세대 둘 다 있으면 오피스텔 우선."""
        item = _make_floor_item(main_purps="업무시설", etc_purps="오피스텔 다세대")
        assert map_floor_item_to_property_candidate(item) == PropertyTypeEnum.OFFICETEL

    def test_dagagu_takes_precedence_over_detached(self):
        """다가구 키워드가 있으면 단독이 아니라 다가구로 매핑."""
        item = _make_floor_item(main_purps="단독주택", etc_purps="다가구")
        assert map_floor_item_to_property_candidate(item) == PropertyTypeEnum.DAGAGU


# ===========================================================================
# resolve_property_type_from_floor_items
# ===========================================================================


class TestResolvePropertyTypeFromFloorItems:
    def test_single_candidate_resolved(self):
        items = [
            _make_floor_item(main_purps="공동주택", etc_purps="아파트"),
            _make_floor_item(main_purps="공동주택", etc_purps="아파트"),
        ]
        result, candidates = resolve_property_type_from_floor_items(items)

        assert result == PropertyTypeEnum.APARTMENT
        assert candidates == [PropertyTypeEnum.APARTMENT]

    def test_multiple_candidates_returns_none(self):
        items = [
            _make_floor_item(main_purps="공동주택", etc_purps="아파트"),
            _make_floor_item(main_purps="업무시설", etc_purps="오피스텔"),
        ]
        result, candidates = resolve_property_type_from_floor_items(items)

        assert result is None
        assert PropertyTypeEnum.APARTMENT in candidates
        assert PropertyTypeEnum.OFFICETEL in candidates

    def test_no_residential_returns_empty(self):
        items = [_make_floor_item(main_purps="판매시설", etc_purps="대형마트")]
        result, candidates = resolve_property_type_from_floor_items(items)

        assert result is None
        assert candidates == []

    def test_empty_items_returns_empty(self):
        result, candidates = resolve_property_type_from_floor_items([])

        assert result is None
        assert candidates == []

    def test_candidates_are_deduplicated(self):
        """같은 유형 3건이면 후보는 1건."""
        items = [
            _make_floor_item(main_purps="업무시설", etc_purps="오피스텔"),
            _make_floor_item(main_purps="업무시설", etc_purps="오피스텔"),
            _make_floor_item(main_purps="업무시설", etc_purps="오피스텔"),
        ]
        result, candidates = resolve_property_type_from_floor_items(items)

        assert result == PropertyTypeEnum.OFFICETEL
        assert candidates == [PropertyTypeEnum.OFFICETEL]


# ===========================================================================
# resolve_property_type_from_validated_address (통합 — API 모킹)
# ===========================================================================


class TestResolvePropertyTypeFromValidatedAddress:
    """외부 API를 모킹하여 판정 분기 7가지를 검증한다."""

    @pytest.mark.asyncio
    async def test_resolved_single_match(self):
        """층 정보 있고, 주거 후보 1건 → RESOLVED."""
        addr = _make_validated_address(floor="3")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트"}]
        )
        floor_resp = _wrap_api_response(
            [
                _make_floor_item(
                    flr_no=3, flr_gb="지상", main_purps="공동주택", etc_purps="아파트"
                )
            ]
        )

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.property_type is not None
        assert result.reason == REASON_SINGLE_RESIDENTIAL_MATCH
        assert result.property_type == PropertyTypeEnum.APARTMENT
        assert result.candidates == [PropertyTypeEnum.APARTMENT]

    @pytest.mark.asyncio
    async def test_no_floor_title_single_match(self):
        """층 없음 + 표제부 단일 주거 → TITLE_SINGLE_MATCH로 확정."""
        addr = _make_validated_address(floor=None, ho=None)
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "단독주택", "etcPurps": "다가구주택"}]
        )
        floor_resp = _empty_api_response()

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.property_type == PropertyTypeEnum.DAGAGU
        assert result.reason == REASON_TITLE_SINGLE_MATCH

    @pytest.mark.asyncio
    async def test_no_floor_title_multiple_candidates(self):
        """층 없음 + 표제부 복수 후보 → 수동 선택."""
        addr = _make_validated_address(floor=None, ho=None)
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트 오피스텔"}]
        )
        floor_resp = _empty_api_response()

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.property_type is None
        assert result.reason == REASON_MULTIPLE_RESIDENTIAL_CANDIDATES
        assert len(result.candidates) >= 2

    @pytest.mark.asyncio
    async def test_no_floor_no_title_info(self):
        """층 없음 + 표제부 비주택 → NO_FLOOR_INFO."""
        addr = _make_validated_address(floor=None, ho=None)
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "판매시설", "etcPurps": "대형마트"}]
        )
        floor_resp = _empty_api_response()

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.property_type is None
        assert result.reason == REASON_NO_FLOOR_INFO

    @pytest.mark.asyncio
    async def test_floor_not_found_title_fallback_single(self):
        """해당 층 없음 + 표제부 단일 후보 → 표제부 fallback 자동확정."""
        addr = _make_validated_address(floor="10")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트"}]
        )
        floor_resp = _wrap_api_response([_make_floor_item(flr_no=3, flr_gb="지상")])

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.property_type == PropertyTypeEnum.APARTMENT
        assert result.reason == REASON_TITLE_SINGLE_MATCH

    @pytest.mark.asyncio
    async def test_floor_not_found_title_fallback_multiple(self):
        """해당 층 없음 + 표제부 복수 후보 → 수동선택(후보 좁혀줌)."""
        addr = _make_validated_address(floor="10")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트, 오피스텔"}]
        )
        floor_resp = _wrap_api_response([_make_floor_item(flr_no=3, flr_gb="지상")])

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.property_type is None
        assert result.reason == REASON_MULTIPLE_RESIDENTIAL_CANDIDATES
        assert PropertyTypeEnum.APARTMENT in result.candidates
        assert PropertyTypeEnum.OFFICETEL in result.candidates

    @pytest.mark.asyncio
    async def test_floor_not_found_no_title_fallback(self):
        """해당 층 없음 + 표제부 판정 불가 → FLOOR_NOT_FOUND."""
        addr = _make_validated_address(floor="10")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "제2종근린생활시설", "etcPurps": "사무실"}]
        )
        floor_resp = _wrap_api_response([_make_floor_item(flr_no=3, flr_gb="지상")])

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.property_type is None
        assert result.reason == REASON_FLOOR_NOT_FOUND

    @pytest.mark.asyncio
    async def test_manual_required_multiple_candidates(self):
        """주거 후보 2건 이상 → MANUAL_REQUIRED / MULTIPLE_RESIDENTIAL_CANDIDATES."""
        addr = _make_validated_address(floor="5")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트"}]
        )
        floor_resp = _wrap_api_response(
            [
                _make_floor_item(
                    flr_no=5, flr_gb="지상", main_purps="공동주택", etc_purps="아파트"
                ),
                _make_floor_item(
                    flr_no=5, flr_gb="지상", main_purps="업무시설", etc_purps="오피스텔"
                ),
            ]
        )

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.reason == REASON_MULTIPLE_RESIDENTIAL_CANDIDATES
        assert len(result.candidates) == 2

    @pytest.mark.asyncio
    async def test_manual_required_no_residential_candidate(self):
        """층은 매칭되지만 주거 후보 0건 → NO_RESIDENTIAL_CANDIDATE."""
        addr = _make_validated_address(floor="1")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트"}]
        )
        floor_resp = _wrap_api_response(
            [
                _make_floor_item(
                    flr_no=1, flr_gb="지상", main_purps="판매시설", etc_purps="소매점"
                )
            ]
        )

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.reason == REASON_NO_RESIDENTIAL_CANDIDATE
        assert result.candidates == []

    @pytest.mark.asyncio
    async def test_manual_required_title_non_residential(self):
        """층별개요 빈 응답 + 표제부 비주택 → TITLE_NON_RESIDENTIAL."""
        addr = _make_validated_address(floor="1")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "판매시설", "etcPurps": "대형마트"}]
        )
        floor_resp = _empty_api_response()

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.reason == REASON_TITLE_NON_RESIDENTIAL

    @pytest.mark.asyncio
    async def test_manual_required_ledger_lookup_no_result(self):
        """표제부·층별개요 모두 빈 응답 + fallback 실패 → LEDGER_LOOKUP_NO_RESULT."""
        addr = _make_validated_address(floor="1")
        title_resp = _empty_api_response()
        floor_resp = _empty_api_response()

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.find_fallback_address_params",
                new_callable=AsyncMock,
                return_value=None,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=httpx.AsyncClient(),
                service_key="test-key",
            )

        assert result.reason == REASON_LEDGER_LOOKUP_NO_RESULT
        assert result.corrected_address_params is None


# ===========================================================================
# 전유공용면적 — _normalize_dong_ho / _match_exclusive_use_items
# ===========================================================================


class TestNormalizeDongHo:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("403호", "403"),
            ("403", "403"),
            ("101동", "101"),
            ("A동", "A"),
            ("  301호 ", "301"),
            ("B동 ", "B"),
        ],
    )
    def test_strips_suffixes(self, raw: str, expected: str):
        assert _normalize_dong_ho(raw) == expected


def _make_exclusive_use_item(
    *,
    ho_nm: str = "301",
    dong_nm: str = "",
    area: float = 15.28,
    gb_cd: str = "1",
) -> dict:
    """테스트용 전유공용면적 item."""
    return {
        "hoNm": ho_nm,
        "dongNm": dong_nm,
        "area": area,
        "exposPubuseGbCd": gb_cd,
        "exposPubuseGbCdNm": "전유" if gb_cd == "1" else "공용",
        "mainPurpsCdNm": "아파트",
    }


class TestNormalizeHoNm:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("1406", "1406"),
            ("1406호", "1406"),
            ("아파트 1406", "1406"),
            ("오피스텔 905", "905"),
            ("상가 B128", "B128"),
            ("9층 903호", "903"),
            ("상가1층 110호", "110"),
            ("지하101", "B101"),
            ("비01", "B01"),
            ("비상계단", "비상계단"),  # 숫자 lookahead로 overreach 방지
            ("", ""),
            ("  301호  ", "301"),
        ],
    )
    def test_extended_normalizer(self, raw: str, expected: str):
        assert _normalize_ho_nm(raw) == expected


class TestMatchExclusiveUseItems:
    def test_filters_exclusive_only(self):
        """exposPubuseGbCd=="1"(전유부)만 매칭한다."""
        items = [
            _make_exclusive_use_item(ho_nm="301", gb_cd="1", area=15.28),
            _make_exclusive_use_item(ho_nm="301", gb_cd="2", area=14.50),
        ]
        result = _match_exclusive_use_items(items, dong_nm=None, ho_nm="301")
        assert len(result.matched) == 1
        assert result.matched[0]["area"] == 15.28
        assert result.dong_candidates == []

    def test_ho_normalized_matching(self):
        """'403호' vs '403' 정규화 매칭."""
        items = [_make_exclusive_use_item(ho_nm="403호", area=16.72)]
        result = _match_exclusive_use_items(items, dong_nm=None, ho_nm="403")
        assert len(result.matched) == 1

    def test_ho_noisy_prefix_matching(self):
        """용도/층 접두가 붙은 hoNm도 정규화로 매칭된다 (D 시나리오)."""
        items = [
            _make_exclusive_use_item(ho_nm="아파트 1406", area=84.5),
            _make_exclusive_use_item(ho_nm="9층 903호", area=59.2),
        ]
        r1 = _match_exclusive_use_items(items, dong_nm=None, ho_nm="1406")
        assert len(r1.matched) == 1
        assert r1.matched[0]["area"] == 84.5
        r2 = _match_exclusive_use_items(items, dong_nm=None, ho_nm="903")
        assert len(r2.matched) == 1
        assert r2.matched[0]["area"] == 59.2

    def test_dong_filtering_single_result(self):
        """복수 매칭 + 정확한 동으로 1건 좁혀지면 진행."""
        items = [
            _make_exclusive_use_item(ho_nm="301", dong_nm="101동", area=15.28),
            _make_exclusive_use_item(ho_nm="301", dong_nm="102동", area=16.00),
        ]
        result = _match_exclusive_use_items(items, dong_nm="101", ho_nm="301")
        assert len(result.matched) == 1
        assert result.matched[0]["area"] == 15.28
        assert result.dong_candidates == []

    def test_multi_match_without_dong_returns_candidates(self):
        """복수 매칭 + dong_nm 없음 → candidates 반환, matched 비어있음."""
        items = [
            _make_exclusive_use_item(ho_nm="101", dong_nm="현대그린아파트", area=59.3),
            _make_exclusive_use_item(ho_nm="101", dong_nm="상가동", area=24.1),
        ]
        result = _match_exclusive_use_items(items, dong_nm=None, ho_nm="101호")
        assert result.matched == []
        assert result.dong_candidates == ["현대그린아파트", "상가동"]

    def test_multi_match_with_wrong_dong_returns_candidates(self):
        """복수 매칭 + 틀린 dong_nm → candidates 반환 (기존 fallback 폐기)."""
        items = [
            _make_exclusive_use_item(ho_nm="301", dong_nm="101동", area=15.28),
            _make_exclusive_use_item(ho_nm="301", dong_nm="102동", area=16.00),
        ]
        result = _match_exclusive_use_items(items, dong_nm="999", ho_nm="301")
        assert result.matched == []
        assert result.dong_candidates == ["101동", "102동"]

    def test_candidates_deduplicate_and_skip_empty(self):
        """candidates는 distinct이고 빈 dongNm은 제외된다."""
        items = [
            _make_exclusive_use_item(ho_nm="101", dong_nm="A동"),
            _make_exclusive_use_item(ho_nm="101", dong_nm="A동"),
            _make_exclusive_use_item(ho_nm="101", dong_nm=""),
            _make_exclusive_use_item(ho_nm="101", dong_nm="B동"),
        ]
        result = _match_exclusive_use_items(items, dong_nm=None, ho_nm="101")
        assert result.matched == []
        assert result.dong_candidates == ["A동", "B동"]

    def test_no_ho_returns_all_exclusive(self):
        """호수가 None이면 전유부 전체가 matched로 반환된다 (ambiguity 판정 제외)."""
        items = [
            _make_exclusive_use_item(ho_nm="301", area=15.28),
            _make_exclusive_use_item(ho_nm="302", area=16.00),
        ]
        result = _match_exclusive_use_items(items, dong_nm=None, ho_nm=None)
        assert len(result.matched) == 2
        assert result.dong_candidates == []

    def test_no_match_returns_empty(self):
        """호수 매칭 0건 → matched=[], candidates=[]."""
        items = [_make_exclusive_use_item(ho_nm="999", area=20.0)]
        result = _match_exclusive_use_items(items, dong_nm=None, ho_nm="301")
        assert result.matched == []
        assert result.dong_candidates == []


# ===========================================================================
# fetch_exclusive_area
# ===========================================================================

_DEFAULT_ADDR_PARAMS = LedgerAddressParams(
    b_code="1123010300",
    main_address_no="1213",
    sub_address_no="0",
    mountain_yn="0",
    road_address="서울특별시 동대문구 회기로 14",
)


def _wrap_exclusive_use_response(
    items: list[dict],
    total_count: int | None = None,
    num_of_rows: int = 100,
) -> dict:
    """전유공용면적 API 응답을 감싼다."""
    count = total_count if total_count is not None else len(items)
    return {
        "response": {
            "header": {"resultCode": "00"},
            "body": {
                "items": {"item": items if len(items) != 1 else items[0]},
                "totalCount": count,
                "numOfRows": num_of_rows,
            },
        }
    }


def _make_mock_http_response(json_data: dict) -> MagicMock:
    """httpx.Response를 흉내 내는 MagicMock을 생성한다."""
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = json_data
    return resp


def _make_mock_http_client(response: MagicMock | None = None) -> MagicMock:
    """httpx.AsyncClient를 흉내 내는 MagicMock을 생성한다."""
    client = MagicMock()
    client.get = AsyncMock(return_value=response)
    return client


class TestFetchExclusiveArea:
    @pytest.mark.asyncio
    async def test_single_page_match(self):
        """단일 페이지에서 호수 매칭 -> area 반환."""
        items = [
            _make_exclusive_use_item(ho_nm="301", area=15.28, gb_cd="1"),
            _make_exclusive_use_item(ho_nm="301", area=14.50, gb_cd="2"),
            _make_exclusive_use_item(ho_nm="302", area=16.00, gb_cd="1"),
        ]
        resp = _make_mock_http_response(_wrap_exclusive_use_response(items))
        client = _make_mock_http_client(resp)

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="301"
        )
        assert result.area == 15.28
        assert result.dong_candidates == []

    @pytest.mark.asyncio
    async def test_single_match_returns_matched_dong(self):
        """dong 미입력 + 호 단일 매칭 → matched_dong 에 item의 dongNm 원본값."""
        items = [
            _make_exclusive_use_item(
                dong_nm="가동", ho_nm="202", area=43.06, gb_cd="1"
            ),
            _make_exclusive_use_item(
                dong_nm="가동", ho_nm="301", area=59.30, gb_cd="1"
            ),
        ]
        resp = _make_mock_http_response(_wrap_exclusive_use_response(items))
        client = _make_mock_http_client(resp)

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="202호"
        )
        assert result.area == 43.06
        assert result.dong_candidates == []
        assert result.matched_dong == "가동"

    @pytest.mark.asyncio
    async def test_dong_and_ho_not_passed_to_api(self):
        """dongNm도 hoNm도 서버에 보내지 않고 클라이언트에서 매칭한다."""
        items = [
            _make_exclusive_use_item(dong_nm="A동", ho_nm="301", area=15.28, gb_cd="1"),
        ]
        resp = _make_mock_http_response(_wrap_exclusive_use_response(items))
        client = _make_mock_http_client(resp)

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm="A동", ho_nm="301호"
        )
        assert result.area == 15.28

        call_kwargs = client.get.call_args
        params = call_kwargs.kwargs.get("params") or call_kwargs[1].get("params")
        assert "dongNm" not in params
        assert "hoNm" not in params

    @pytest.mark.asyncio
    async def test_needs_dong_selection(self):
        """복수 동에 동일 호 존재 → area=None + dong_candidates."""
        items = [
            _make_exclusive_use_item(dong_nm="현대그린아파트", ho_nm="101", area=59.3),
            _make_exclusive_use_item(dong_nm="상가동", ho_nm="101", area=24.1),
        ]
        resp = _make_mock_http_response(_wrap_exclusive_use_response(items))
        client = _make_mock_http_client(resp)

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="101호"
        )
        assert result.area is None
        assert result.dong_candidates == ["현대그린아파트", "상가동"]

    @pytest.mark.asyncio
    async def test_no_ho_returns_empty_result(self):
        """ho_nm이 None이면 API 호출 없이 빈 결과."""
        client = MagicMock()
        client.get = AsyncMock()
        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm=None
        )
        assert result.area is None
        assert result.dong_candidates == []
        client.get.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_match_returns_empty_result(self):
        """매칭되는 호수가 없으면 area=None, candidates=[]."""
        items = [_make_exclusive_use_item(ho_nm="999", area=20.0)]
        resp = _make_mock_http_response(_wrap_exclusive_use_response(items))
        client = _make_mock_http_client(resp)

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="301"
        )
        assert result.area is None
        assert result.dong_candidates == []

    @pytest.mark.asyncio
    async def test_api_failure_returns_empty_result(self):
        """API 호출 실패 시 예외 전파하지 않고 빈 결과 반환."""
        client = MagicMock()
        client.get = AsyncMock(side_effect=httpx.HTTPError("connection failed"))

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="301"
        )
        assert result.area is None
        assert result.dong_candidates == []

    @pytest.mark.asyncio
    async def test_partial_page_failure_does_not_confirm_area(self):
        """중간 페이지 실패 시 일부 row만으로 전용면적을 확정하지 않는다."""
        first_page = _make_mock_http_response(
            _wrap_exclusive_use_response(
                [_make_exclusive_use_item(dong_nm="101동", ho_nm="1002", area=84.96)],
                total_count=101,
            )
        )
        client = MagicMock()
        client.get = AsyncMock(
            side_effect=[first_page, httpx.HTTPError("page 2 failed")]
        )

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="1002"
        )
        assert result.area is None
        assert result.dong_candidates == []

    @pytest.mark.asyncio
    async def test_missing_total_count_does_not_confirm_area(self):
        """totalCount를 알 수 없으면 첫 페이지만으로 전용면적을 확정하지 않는다."""
        resp = _make_mock_http_response(
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {
                        "items": {
                            "item": _make_exclusive_use_item(
                                dong_nm="101동", ho_nm="1002", area=84.96
                            )
                        }
                    },
                }
            }
        )
        client = _make_mock_http_client(resp)

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="1002"
        )
        assert result.area is None
        assert result.dong_candidates == []

    @pytest.mark.asyncio
    async def test_empty_response_returns_empty_result(self):
        """응답에 항목이 없으면 area=None, candidates=[]."""
        resp = _make_mock_http_response(
            {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"items": {}, "totalCount": 0},
                }
            }
        )
        client = _make_mock_http_client(resp)

        result = await fetch_exclusive_area(
            _DEFAULT_ADDR_PARAMS, client, "key", dong_nm=None, ho_nm="301"
        )
        assert result.area is None
        assert result.dong_candidates == []


# ===========================================================================
# 도로명주소 정규화 — _normalize_road_address
# ===========================================================================


class TestNormalizeRoadAddress:
    def test_strips_parenthetical_suffix(self):
        assert (
            _normalize_road_address("서울특별시 관악구 난곡로26마길 7(신림동)")
            == "서울특별시 관악구 난곡로26마길 7"
        )

    def test_no_parentheses(self):
        assert (
            _normalize_road_address("서울특별시 강남구 테헤란로 123")
            == "서울특별시 강남구 테헤란로 123"
        )

    def test_empty_string(self):
        assert _normalize_road_address("") == ""

    def test_strips_whitespace(self):
        assert (
            _normalize_road_address("  서울특별시 강남구 테헤란로 123  ")
            == "서울특별시 강남구 테헤란로 123"
        )


# ===========================================================================
# 주변 필지 fallback — find_fallback_address_params
# ===========================================================================

_FALLBACK_ADDR_PARAMS = LedgerAddressParams(
    b_code="1162010200",
    main_address_no="646",
    sub_address_no="323",
    mountain_yn="0",
    road_address="서울특별시 관악구 난곡로26마길 7(신림동)",
)


def _make_title_response_with_road(road_address: str) -> dict:
    """newPlatPlc 필드를 가진 표제부 응답을 생성한다."""
    return _wrap_api_response(
        [
            {
                "newPlatPlc": road_address,
                "mainPurpsCdNm": "공동주택",
                "etcPurps": "아파트",
            }
        ]
    )


class TestFindFallbackAddressParams:
    @pytest.mark.asyncio
    async def test_finds_matching_parcel_at_offset_2(self):
        """ji+2에서 도로명주소가 일치하는 필지를 찾는다."""
        target_road = "서울특별시 관악구 난곡로26마길 7"

        async def mock_call_ledger_api(
            *, url, api_name, address_params, http_client, service_key
        ):
            ji = int(address_params.sub_address_no)
            if ji == 325:  # offset +2
                return _make_title_response_with_road(target_road)
            return _empty_api_response()

        with patch(
            "app.domains.nest.utils.building_ledger._call_ledger_api",
            side_effect=mock_call_ledger_api,
        ):
            result = await find_fallback_address_params(
                address_params=_FALLBACK_ADDR_PARAMS,
                http_client=MagicMock(),
                service_key="test-key",
            )

        assert result is not None
        assert result.sub_address_no == "325"

    @pytest.mark.asyncio
    async def test_returns_none_when_no_match(self):
        """범위 내 일치하는 필지가 없으면 None을 반환한다."""

        async def mock_call_ledger_api(
            *, url, api_name, address_params, http_client, service_key
        ):
            return _empty_api_response()

        with patch(
            "app.domains.nest.utils.building_ledger._call_ledger_api",
            side_effect=mock_call_ledger_api,
        ):
            result = await find_fallback_address_params(
                address_params=_FALLBACK_ADDR_PARAMS,
                http_client=MagicMock(),
                service_key="test-key",
            )

        assert result is None

    @pytest.mark.asyncio
    async def test_skips_different_road_address(self):
        """도로명주소가 다른 필지는 무시한다."""

        async def mock_call_ledger_api(
            *, url, api_name, address_params, http_client, service_key
        ):
            return _make_title_response_with_road("서울특별시 관악구 다른로 99")

        with patch(
            "app.domains.nest.utils.building_ledger._call_ledger_api",
            side_effect=mock_call_ledger_api,
        ):
            result = await find_fallback_address_params(
                address_params=_FALLBACK_ADDR_PARAMS,
                http_client=MagicMock(),
                service_key="test-key",
            )

        assert result is None

    @pytest.mark.asyncio
    async def test_continues_on_api_error(self):
        """개별 API 호출 실패 시 건너뛰고 다음 후보를 시도한다."""
        target_road = "서울특별시 관악구 난곡로26마길 7"
        call_count = 0

        async def mock_call_ledger_api(
            *, url, api_name, address_params, http_client, service_key
        ):
            nonlocal call_count
            call_count += 1
            ji = int(address_params.sub_address_no)
            if ji == 324:  # offset +1
                raise InternalServerErrorException(detail="API 오류")
            if ji == 325:  # offset +2
                return _make_title_response_with_road(target_road)
            return _empty_api_response()

        with patch(
            "app.domains.nest.utils.building_ledger._call_ledger_api",
            side_effect=mock_call_ledger_api,
        ):
            result = await find_fallback_address_params(
                address_params=_FALLBACK_ADDR_PARAMS,
                http_client=MagicMock(),
                service_key="test-key",
            )

        assert result is not None
        assert result.sub_address_no == "325"
        assert call_count >= 3  # 324(에러) + 322 + 325(성공)

    @pytest.mark.asyncio
    async def test_negative_ji_skipped(self):
        """음수 ji 후보는 건너뛴다."""
        params = LedgerAddressParams(
            b_code="1162010200",
            main_address_no="646",
            sub_address_no="0",
            mountain_yn="0",
            road_address="서울특별시 관악구 난곡로26마길 7(신림동)",
        )

        async def mock_call_ledger_api(
            *, url, api_name, address_params, http_client, service_key
        ):
            ji = int(address_params.sub_address_no)
            assert ji >= 0, f"음수 ji가 호출됨: {ji}"
            return _empty_api_response()

        with patch(
            "app.domains.nest.utils.building_ledger._call_ledger_api",
            side_effect=mock_call_ledger_api,
        ):
            result = await find_fallback_address_params(
                address_params=params,
                http_client=MagicMock(),
                service_key="test-key",
            )

        assert result is None


# ===========================================================================
# resolve 함수 + fallback 통합 — corrected_address_params 전파
# ===========================================================================


class TestResolveFallbackIntegration:
    @pytest.mark.asyncio
    async def test_fallback_success_propagates_corrected_params(self):
        """fallback 성공 시 corrected_address_params가 결과에 포함된다."""
        addr = _make_validated_address(floor="4")
        corrected = LedgerAddressParams(
            b_code="1168010500",
            main_address_no="123",
            sub_address_no="47",
            mountain_yn="0",
            road_address="서울특별시 강남구 테헤란로 123",
        )
        title_with_data = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트"}]
        )
        floor_with_data = _wrap_api_response(
            [
                _make_floor_item(
                    flr_no=4,
                    flr_gb="지상",
                    main_purps="공동주택",
                    etc_purps="아파트",
                )
            ]
        )

        call_count = {"title": 0, "floor": 0}

        async def mock_title(address_params, http_client, service_key):
            call_count["title"] += 1
            if call_count["title"] == 1:
                return _empty_api_response()  # 원본 0건
            return title_with_data  # fallback 후

        async def mock_floor(address_params, http_client, service_key):
            call_count["floor"] += 1
            if call_count["floor"] == 1:
                return _empty_api_response()
            return floor_with_data

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                side_effect=mock_title,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                side_effect=mock_floor,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.find_fallback_address_params",
                new_callable=AsyncMock,
                return_value=corrected,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=MagicMock(),
                service_key="test-key",
            )

        assert result.property_type == PropertyTypeEnum.APARTMENT
        assert result.corrected_address_params == corrected

    @pytest.mark.asyncio
    async def test_no_fallback_when_data_exists(self):
        """표제부 데이터가 있으면 fallback이 호출되지 않는다."""
        addr = _make_validated_address(floor="3")
        title_resp = _wrap_api_response(
            [{"mainPurpsCdNm": "공동주택", "etcPurps": "아파트"}]
        )
        floor_resp = _wrap_api_response(
            [
                _make_floor_item(
                    flr_no=3,
                    flr_gb="지상",
                    main_purps="공동주택",
                    etc_purps="아파트",
                )
            ]
        )
        mock_fallback = AsyncMock(return_value=None)

        with (
            patch(
                "app.domains.nest.utils.building_ledger.call_building_ledger_title",
                new_callable=AsyncMock,
                return_value=title_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.call_floor_outline",
                new_callable=AsyncMock,
                return_value=floor_resp,
            ),
            patch(
                "app.domains.nest.utils.building_ledger.find_fallback_address_params",
                mock_fallback,
            ),
        ):
            result = await resolve_property_type_from_validated_address(
                validated_address=addr,
                http_client=MagicMock(),
                service_key="test-key",
            )

        assert result.property_type == PropertyTypeEnum.APARTMENT
        assert result.corrected_address_params is None
        mock_fallback.assert_not_called()
