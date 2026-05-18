"""건축물대장 기반 property_type 판정 유틸리티."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

import httpx

from app.core.exceptions import InternalServerErrorException
from app.domains.nest.utils.address_validation import ValidatedNestAddress
from app.models.enums import PropertyTypeEnum

logger = logging.getLogger("nest.building_ledger")

TITLE_INFO_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
FLOOR_OUTLINE_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrFlrOulnInfo"
EXCLUSIVE_USE_URL = (
    "http://apis.data.go.kr/1613000/BldRgstHubService/getBrExposPubuseAreaInfo"
)
BUILDING_LEDGER_TIMEOUT = 10.0
EXCLUSIVE_USE_PAGE_SIZE = 100
EXCLUSIVE_USE_MAX_PAGES = 100

# property_type 판정 사유 (프론트 안내 메시지 분기용 문자열 상수)
REASON_SINGLE_RESIDENTIAL_MATCH = "SINGLE_RESIDENTIAL_MATCH"
REASON_TITLE_SINGLE_MATCH = "TITLE_SINGLE_MATCH"
REASON_NO_FLOOR_INFO = "NO_FLOOR_INFO"
REASON_FLOOR_NOT_FOUND = "FLOOR_NOT_FOUND"
REASON_NO_RESIDENTIAL_CANDIDATE = "NO_RESIDENTIAL_CANDIDATE"
REASON_MULTIPLE_RESIDENTIAL_CANDIDATES = "MULTIPLE_RESIDENTIAL_CANDIDATES"
REASON_TITLE_NON_RESIDENTIAL = "TITLE_NON_RESIDENTIAL"
REASON_LEDGER_LOOKUP_NO_RESULT = "LEDGER_LOOKUP_NO_RESULT"

_BASEMENT_FLOOR_RE = re.compile(r"^(?:B|지하)(?P<floor>\d+)$", re.IGNORECASE)
_GROUND_FLOOR_RE = re.compile(r"^(?P<floor>\d+)$")

_RESIDENTIAL_KEYWORDS = (
    "아파트",
    "다세대",
    "연립",
    "도시형생활주택",
    "오피스텔",
    "다가구",
    "다가구주택",
    "단독주택",
    "공동주택",
    "주택",
)
_VILLA_KEYWORDS = ("다세대", "연립", "도시형생활주택")


@dataclass(frozen=True)
class LedgerAddressParams:
    """건축물대장 API 호출에 필요한 주소 파라미터."""

    b_code: str
    main_address_no: str
    sub_address_no: str
    mountain_yn: str
    road_address: str


@dataclass(frozen=True)
class PropertyTypeResolutionResult:
    """property_type 자동 판정 결과."""

    property_type: PropertyTypeEnum | None
    reason: str | None
    candidates: list[PropertyTypeEnum]
    raw_title_response: dict | None = None
    raw_floor_response: dict | None = None
    corrected_address_params: LedgerAddressParams | None = None


def build_ledger_address_params(
    validated_address: ValidatedNestAddress,
) -> LedgerAddressParams:
    """
    검증된 주소에서 건축물대장 API 파라미터를 구성한다.

    Input:
        validated_address (ValidatedNestAddress): 행정안전부 검증 완료된 주소 데이터

    Output:
        LedgerAddressParams: 건축물대장 API 호출에 필요한 주소 파라미터
    """

    return LedgerAddressParams(
        b_code=validated_address.adm_cd,
        main_address_no=validated_address.lnbr_mnnm,
        sub_address_no=validated_address.lnbr_slno,
        mountain_yn=validated_address.mt_yn,
        road_address=validated_address.road_address,
    )


def _build_common_params(
    address_params: LedgerAddressParams,
    service_key: str,
) -> dict[str, str | int]:
    """
    건축물대장 API 공통 쿼리 파라미터를 구성한다.

    Input:
        address_params (LedgerAddressParams): 주소 파라미터
        service_key (str): 공공데이터포털 API 서비스 키

    Output:
        dict[str, str | int]: API 요청용 쿼리 파라미터 딕셔너리
    """
    return {
        "serviceKey": service_key,
        "sigunguCd": address_params.b_code[:5],
        "bjdongCd": address_params.b_code[5:],
        "platGbCd": address_params.mountain_yn,
        "bun": address_params.main_address_no.zfill(4),
        "ji": (address_params.sub_address_no or "0").zfill(4),
        "_type": "json",
        "numOfRows": 100,
        "pageNo": 1,
    }


async def _call_ledger_api(
    url: str,
    api_name: str,
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> dict:
    """
    건축물대장 API를 호출하고 응답을 반환한다.

    Input:
        url (str): API 엔드포인트 URL
        api_name (str): 로깅용 API 이름 (예: "건축물대장 표제부")
        address_params (LedgerAddressParams): 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 공공데이터포털 API 서비스 키

    Output:
        dict: API 응답 JSON

    Exception:
        InternalServerErrorException(500): API 호출 실패 또는 응답 오류 시
    """
    params = _build_common_params(address_params, service_key)

    logger.info(
        "%s 조회: sigunguCd=%s bjdongCd=%s bun=%s ji=%s",
        api_name,
        params["sigunguCd"],
        params["bjdongCd"],
        params["bun"],
        params["ji"],
    )

    try:
        response = await http_client.get(
            url,
            params=params,
            timeout=BUILDING_LEDGER_TIMEOUT,
        )
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise InternalServerErrorException(
            detail=f"{api_name} API 호출에 실패했습니다."
        ) from exc

    header = (data.get("response") or {}).get("header") or {}
    result_code = str(header.get("resultCode", ""))
    if result_code and result_code not in {"00", "0"}:
        raise InternalServerErrorException(detail=f"{api_name} API 응답 오류입니다.")

    return data


async def call_building_ledger_title(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> dict:
    """
    건축물대장 표제부 API를 호출한다.

    Input:
        address_params (LedgerAddressParams): 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 공공데이터포털 API 서비스 키

    Output:
        dict: 표제부 API 응답 JSON

    Exception:
        InternalServerErrorException(500): API 호출 실패 또는 응답 오류 시
    """

    return await _call_ledger_api(
        url=TITLE_INFO_URL,
        api_name="건축물대장 표제부",
        address_params=address_params,
        http_client=http_client,
        service_key=service_key,
    )


async def call_floor_outline(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> dict:
    """
    건축물대장 층별개요 API를 호출한다.

    Input:
        address_params (LedgerAddressParams): 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 공공데이터포털 API 서비스 키

    Output:
        dict: 층별개요 API 응답 JSON

    Exception:
        InternalServerErrorException(500): API 호출 실패 또는 응답 오류 시
    """

    return await _call_ledger_api(
        url=FLOOR_OUTLINE_URL,
        api_name="건축물대장 층별개요",
        address_params=address_params,
        http_client=http_client,
        service_key=service_key,
    )


def _extract_items(raw_response: dict | None) -> list[dict]:
    """
    API 응답에서 items 배열을 추출한다.

    Input:
        raw_response (dict | None): 건축물대장 API 원본 응답

    Output:
        list[dict]: items 배열. 빈 응답이면 빈 리스트
    """
    if not raw_response:
        return []

    body = (raw_response.get("response") or {}).get("body") or {}
    items = (body.get("items") or {}).get("item")
    if items is None:
        return []
    if isinstance(items, dict):
        return [items]
    if isinstance(items, list):
        return [item for item in items if isinstance(item, dict)]
    return []


def _combined_purpose_text(item: dict) -> str:
    """
    mainPurpsCdNm과 etcPurps를 합쳐 하나의 용도 문자열로 반환한다.

    Input:
        item (dict): 건축물대장 API 응답 항목

    Output:
        str: 결합된 용도 문자열
    """
    return " ".join(
        part.strip()
        for part in [
            str(item.get("mainPurpsCdNm") or ""),
            str(item.get("etcPurps") or ""),
        ]
        if str(part or "").strip()
    )


def _select_title_item(raw_title_response: dict | None) -> dict | None:
    """
    표제부 응답에서 대표 item을 선택한다.

    Input:
        raw_title_response (dict | None): 표제부 API 원본 응답

    Output:
        dict | None: 대표 item. 응답이 비어있으면 None

    Description:
        대단지 아파트 등은 부속건물(어린이집, 경비실 등)이 items[0]으로
        올라올 수 있으므로 다음 우선순위로 선택한다:
        1) 주거 키워드가 포함된 항목
        2) 지상 층수(grndFlrCnt)가 가장 높은 항목
        3) items[0]
    """
    items = _extract_items(raw_title_response)
    if not items:
        return None

    for item in items:
        combined_text = _combined_purpose_text(item)
        if any(keyword in combined_text for keyword in _RESIDENTIAL_KEYWORDS):
            return item

    def _floor_count(item: dict) -> int:
        try:
            return int(item.get("grndFlrCnt") or 0)
        except (ValueError, TypeError):
            return 0

    return max(items, key=_floor_count)


def _resolve_property_type_from_title(
    title_item: dict | None,
) -> tuple[PropertyTypeEnum | None, list[PropertyTypeEnum]]:
    """
    표제부 item의 용도에서 property_type을 판정한다.

    Input:
        title_item (dict | None): 표제부 대표 item

    Output:
        tuple[PropertyTypeEnum | None, list[PropertyTypeEnum]]:
            (확정된 주택유형 또는 None, 후보 목록)
    """

    if title_item is None:
        return None, []

    combined_text = _combined_purpose_text(title_item)
    main_purpose = str(title_item.get("mainPurpsCdNm") or "").strip()

    candidates: list[PropertyTypeEnum] = []

    if "오피스텔" in combined_text or main_purpose == "오피스텔":
        candidates.append(PropertyTypeEnum.OFFICETEL)
    # 다가구주택은 법적으로 단독주택의 하위 분류라서
    # mainPurpsCdNm="단독주택", etcPurps="다가구주택"으로 표기된다.
    # 다가구 키워드가 있으면 단독주택이 아닌 다가구로 판정해야
    # 체크리스트 항목이 올바르게 매핑된다.
    has_dagagu = "다가구" in combined_text or "다가구주택" in combined_text
    if has_dagagu:
        candidates.append(PropertyTypeEnum.DAGAGU)
    if not has_dagagu and (main_purpose == "단독주택" or "단독주택" in combined_text):
        candidates.append(PropertyTypeEnum.DETACHED)
    if "아파트" in combined_text:
        candidates.append(PropertyTypeEnum.APARTMENT)
    if any(keyword in combined_text for keyword in _VILLA_KEYWORDS):
        candidates.append(PropertyTypeEnum.VILLA)

    candidates = _dedupe_candidates(candidates)

    if len(candidates) == 1:
        return candidates[0], candidates
    return None, candidates


def _infer_floor_from_ho(ho: str | None) -> int | None:
    """
    호수 숫자에서 층을 추론한다.

    Input:
        ho (str | None): 호수 문자열 (예: "301", "1502")

    Output:
        int | None: 추론된 층 번호. 3자리→첫1자리, 4자리→앞2자리. 추론 불가 시 None
    """

    if not ho:
        return None
    digits = re.sub(r"\D", "", ho)
    if len(digits) == 3:
        floor = int(digits[0])
    elif len(digits) == 4:
        floor = int(digits[:2])
    else:
        return None
    return floor if floor >= 1 else None


def extract_floor_no_from_validated_address(
    validated_address: ValidatedNestAddress,
) -> int | None:
    """
    검증된 상세주소의 층 문자열을 정수 층 번호로 변환한다.

    Input:
        validated_address (ValidatedNestAddress): 검증 완료된 주소 데이터

    Output:
        int | None: 정수 층 번호 (지하는 음수). 추론 불가 시 None

    Description:
        명시적 층 정보가 없으면 호수에서 층을 추론한다.
    """

    floor = (validated_address.floor or "").replace(" ", "")
    if not floor:
        return _infer_floor_from_ho(validated_address.ho)

    basement_match = _BASEMENT_FLOOR_RE.fullmatch(floor)
    if basement_match:
        return -int(basement_match.group("floor"))

    ground_match = _GROUND_FLOOR_RE.fullmatch(floor)
    if ground_match:
        return int(ground_match.group("floor"))

    return _infer_floor_from_ho(validated_address.ho)


def select_matching_floor_items(
    raw_floor_response: dict | None,
    floor_no: int,
) -> list[dict]:
    """
    층별개요 응답에서 상세주소와 일치하는 층의 item 목록을 추린다.

    Input:
        raw_floor_response (dict | None): 층별개요 API 원본 응답
        floor_no (int): 대상 층 번호 (지하는 음수)

    Output:
        list[dict]: 해당 층의 item 목록
    """

    items = _extract_items(raw_floor_response)
    is_basement = floor_no < 0
    expected_floor = abs(floor_no)

    matched_items: list[dict] = []
    for item in items:
        try:
            item_floor = int(item.get("flrNo") or 0)
        except (TypeError, ValueError):
            continue

        floor_group = (item.get("flrGbCdNm") or "").strip()
        if item_floor != expected_floor:
            continue
        if is_basement and floor_group != "지하":
            continue
        if not is_basement and floor_group != "지상":
            continue

        matched_items.append(item)

    return matched_items


def map_floor_item_to_property_candidate(item: dict) -> PropertyTypeEnum | None:
    """
    층별개요 item 하나를 주택 유형 후보로 매핑한다.

    Input:
        item (dict): 층별개요 API 응답 항목

    Output:
        PropertyTypeEnum | None: 매핑된 주택 유형. 매핑 불가 시 None
    """

    main_purpose = str(item.get("mainPurpsCdNm") or "").strip()
    combined_text = _combined_purpose_text(item)

    if "오피스텔" in combined_text or main_purpose == "오피스텔":
        return PropertyTypeEnum.OFFICETEL

    if "다가구" in combined_text or "다가구주택" in combined_text:
        return PropertyTypeEnum.DAGAGU

    if main_purpose == "단독주택" or "단독주택" in combined_text:
        return PropertyTypeEnum.DETACHED

    if "아파트" in combined_text:
        return PropertyTypeEnum.APARTMENT

    if any(keyword in combined_text for keyword in _VILLA_KEYWORDS):
        return PropertyTypeEnum.VILLA

    return None


def _dedupe_candidates(
    candidates: list[PropertyTypeEnum],
) -> list[PropertyTypeEnum]:
    """
    후보 리스트를 고정 순서로 중복 제거한다.

    Input:
        candidates (list[PropertyTypeEnum]): 주택 유형 후보 목록

    Output:
        list[PropertyTypeEnum]: 고정 순서로 중복 제거된 후보 목록
    """
    ordered_property_types = (
        PropertyTypeEnum.APARTMENT,
        PropertyTypeEnum.OFFICETEL,
        PropertyTypeEnum.VILLA,
        PropertyTypeEnum.DETACHED,
        PropertyTypeEnum.DAGAGU,
    )
    return [
        candidate for candidate in ordered_property_types if candidate in candidates
    ]


def resolve_property_type_from_floor_items(
    items: list[dict],
) -> tuple[PropertyTypeEnum | None, list[PropertyTypeEnum]]:
    """
    층별개요 item 목록에서 property_type 후보를 집계한다.

    Input:
        items (list[dict]): 해당 층의 층별개요 item 목록

    Output:
        tuple[PropertyTypeEnum | None, list[PropertyTypeEnum]]:
            (확정된 주택유형 또는 None, 후보 목록)
    """

    candidates = _dedupe_candidates(
        [
            candidate
            for candidate in (
                map_floor_item_to_property_candidate(item) for item in items
            )
            if candidate is not None
        ]
    )

    if len(candidates) == 1:
        return candidates[0], candidates

    return None, candidates


def _is_title_non_residential(title_item: dict | None) -> bool:
    """
    표제부 item이 비주거 용도인지 판정한다.

    Input:
        title_item (dict | None): 표제부 대표 item

    Output:
        bool: 비주거 용도이면 True
    """
    if title_item is None:
        return False

    main_purpose = str(title_item.get("mainPurpsCdNm") or "").strip()
    combined_text = _combined_purpose_text(title_item)

    if any(keyword in combined_text for keyword in _RESIDENTIAL_KEYWORDS):
        return False

    return main_purpose not in {"공동주택", "단독주택", "오피스텔"}


def _build_result(
    *,
    property_type: PropertyTypeEnum | None,
    reason: str | None,
    candidates: list[PropertyTypeEnum],
    raw_title_response: dict | None,
    raw_floor_response: dict | None,
    corrected_address_params: LedgerAddressParams | None = None,
) -> PropertyTypeResolutionResult:
    """
    판정 결과를 로깅하고 PropertyTypeResolutionResult를 생성한다.

    Input:
        property_type (PropertyTypeEnum | None): 확정된 주택유형 또는 None
        reason (str | None): 판정 사유 문자열 상수
        candidates (list[PropertyTypeEnum]): 주택 유형 후보 목록
        raw_title_response (dict | None): 표제부 API 원본 응답
        raw_floor_response (dict | None): 층별개요 API 원본 응답
        corrected_address_params (LedgerAddressParams | None): 주변 필지 fallback으로
            보정된 주소 파라미터. fallback 미사용 시 None.

    Output:
        PropertyTypeResolutionResult: 판정 결과 데이터클래스
    """
    logger.info(
        "property_type 판정 완료: type=%s, reason=%s, candidates=%s",
        property_type.value if property_type else None,
        reason,
        [c.value for c in candidates],
    )
    return PropertyTypeResolutionResult(
        property_type=property_type,
        reason=reason,
        candidates=candidates,
        raw_title_response=raw_title_response,
        raw_floor_response=raw_floor_response,
        corrected_address_params=corrected_address_params,
    )


def _resolve_without_floor(
    *,
    title_item: dict | None,
    raw_title_response: dict | None,
    raw_floor_response: dict | None,
    corrected_address_params: LedgerAddressParams | None = None,
) -> PropertyTypeResolutionResult:
    """
    층 정보가 없을 때 표제부 기반으로 판정한다.

    Input:
        title_item (dict | None): 표제부 대표 item
        raw_title_response (dict | None): 표제부 API 원본 응답
        raw_floor_response (dict | None): 층별개요 API 원본 응답
        corrected_address_params (LedgerAddressParams | None): 주변 필지 fallback으로
            보정된 주소 파라미터. fallback 미사용 시 None.

    Output:
        PropertyTypeResolutionResult: 판정 결과 데이터클래스

    Description:
        표제부 용도 기반으로 주택 유형을 판정한다.
        단일 후보면 확정, 복수 후보면 MULTIPLE_RESIDENTIAL_CANDIDATES,
        후보 없으면 NO_FLOOR_INFO를 반환한다.
    """
    title_property_type, title_candidates = _resolve_property_type_from_title(
        title_item
    )
    if title_property_type is not None:
        return _build_result(
            property_type=title_property_type,
            reason=REASON_TITLE_SINGLE_MATCH,
            candidates=title_candidates,
            raw_title_response=raw_title_response,
            raw_floor_response=raw_floor_response,
            corrected_address_params=corrected_address_params,
        )
    if title_candidates:
        return _build_result(
            property_type=None,
            reason=REASON_MULTIPLE_RESIDENTIAL_CANDIDATES,
            candidates=title_candidates,
            raw_title_response=raw_title_response,
            raw_floor_response=raw_floor_response,
            corrected_address_params=corrected_address_params,
        )
    return _build_result(
        property_type=None,
        reason=REASON_NO_FLOOR_INFO,
        candidates=[],
        raw_title_response=raw_title_response,
        raw_floor_response=raw_floor_response,
        corrected_address_params=corrected_address_params,
    )


async def resolve_property_type_from_validated_address(
    validated_address: ValidatedNestAddress,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> PropertyTypeResolutionResult:
    """
    검증된 주소를 기준으로 property_type 자동 판정을 수행한다.

    Input:
        validated_address (ValidatedNestAddress): 검증 완료된 주소 데이터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 공공데이터포털 API 서비스 키

    Output:
        PropertyTypeResolutionResult: 자동 판정 결과

    Exception:
        InternalServerErrorException(500): 건축물대장 API 호출 실패 시

    Description:
        표제부·층별개요 API를 조회하여 주택 유형을 자동 판정한다.
        층 정보가 없으면 표제부 용도 기반, 있으면 층별개요 기반으로 판정한다.
        표제부·층별개요 모두 0건이면 주변 필지 fallback(ji ±10)을 시도한다.
    """

    address_params = build_ledger_address_params(validated_address)
    corrected_params: LedgerAddressParams | None = None

    raw_title_response = await call_building_ledger_title(
        address_params=address_params,
        http_client=http_client,
        service_key=service_key,
    )
    raw_floor_response = await call_floor_outline(
        address_params=address_params,
        http_client=http_client,
        service_key=service_key,
    )

    title_item = _select_title_item(raw_title_response)
    all_floor_items = _extract_items(raw_floor_response)

    # 표제부·층별개요 모두 0건 → 주변 필지 fallback (ji ±10, 도로명주소 exact match)
    if not all_floor_items and title_item is None:
        try:
            async with asyncio.timeout(_FALLBACK_TIMEOUT):
                fallback_params = await find_fallback_address_params(
                    address_params=address_params,
                    http_client=http_client,
                    service_key=service_key,
                )
                if fallback_params is not None:
                    raw_title_response = await call_building_ledger_title(
                        address_params=fallback_params,
                        http_client=http_client,
                        service_key=service_key,
                    )
                    raw_floor_response = await call_floor_outline(
                        address_params=fallback_params,
                        http_client=http_client,
                        service_key=service_key,
                    )
                    title_item = _select_title_item(raw_title_response)
                    all_floor_items = _extract_items(raw_floor_response)
                    corrected_params = fallback_params
        except TimeoutError:
            logger.warning("주변 필지 fallback 타임아웃 (%.0fs)", _FALLBACK_TIMEOUT)

        if corrected_params is None:
            return _build_result(
                property_type=None,
                reason=REASON_LEDGER_LOOKUP_NO_RESULT,
                candidates=[],
                raw_title_response=raw_title_response,
                raw_floor_response=raw_floor_response,
            )

    floor_no = extract_floor_no_from_validated_address(validated_address)

    if floor_no is None:
        return _resolve_without_floor(
            title_item=title_item,
            raw_title_response=raw_title_response,
            raw_floor_response=raw_floor_response,
            corrected_address_params=corrected_params,
        )

    matching_floor_items = select_matching_floor_items(raw_floor_response, floor_no)

    if not matching_floor_items:
        if not all_floor_items and title_item is None:
            return _build_result(
                property_type=None,
                reason=REASON_LEDGER_LOOKUP_NO_RESULT,
                candidates=[],
                raw_title_response=raw_title_response,
                raw_floor_response=raw_floor_response,
                corrected_address_params=corrected_params,
            )
        if not all_floor_items and _is_title_non_residential(title_item):
            return _build_result(
                property_type=None,
                reason=REASON_TITLE_NON_RESIDENTIAL,
                candidates=[],
                raw_title_response=raw_title_response,
                raw_floor_response=raw_floor_response,
                corrected_address_params=corrected_params,
            )
        # 층별개요에서 해당 층을 찾지 못했지만 표제부로 판정 가능할 수 있다
        title_property_type, title_candidates = _resolve_property_type_from_title(
            title_item
        )
        if title_property_type is not None:
            return _build_result(
                property_type=title_property_type,
                reason=REASON_TITLE_SINGLE_MATCH,
                candidates=title_candidates,
                raw_title_response=raw_title_response,
                raw_floor_response=raw_floor_response,
                corrected_address_params=corrected_params,
            )
        if title_candidates:
            return _build_result(
                property_type=None,
                reason=REASON_MULTIPLE_RESIDENTIAL_CANDIDATES,
                candidates=title_candidates,
                raw_title_response=raw_title_response,
                raw_floor_response=raw_floor_response,
                corrected_address_params=corrected_params,
            )
        return _build_result(
            property_type=None,
            reason=REASON_FLOOR_NOT_FOUND,
            candidates=[],
            raw_title_response=raw_title_response,
            raw_floor_response=raw_floor_response,
            corrected_address_params=corrected_params,
        )

    resolved_property_type, candidates = resolve_property_type_from_floor_items(
        matching_floor_items
    )
    if resolved_property_type is not None:
        return _build_result(
            property_type=resolved_property_type,
            reason=REASON_SINGLE_RESIDENTIAL_MATCH,
            candidates=candidates,
            raw_title_response=raw_title_response,
            raw_floor_response=raw_floor_response,
            corrected_address_params=corrected_params,
        )

    if len(candidates) >= 2:
        return _build_result(
            property_type=None,
            reason=REASON_MULTIPLE_RESIDENTIAL_CANDIDATES,
            candidates=candidates,
            raw_title_response=raw_title_response,
            raw_floor_response=raw_floor_response,
            corrected_address_params=corrected_params,
        )

    reason = (
        REASON_TITLE_NON_RESIDENTIAL
        if _is_title_non_residential(title_item)
        else REASON_NO_RESIDENTIAL_CANDIDATE
    )
    return _build_result(
        property_type=None,
        reason=reason,
        candidates=[],
        raw_title_response=raw_title_response,
        raw_floor_response=raw_floor_response,
        corrected_address_params=corrected_params,
    )


# ---------------------------------------------------------------------------
# 주변 필지 fallback — JUSO 대표 지번과 건축물대장 등록 필지 불일치 대응
# ---------------------------------------------------------------------------

_FALLBACK_JI_RANGE = 10
_FALLBACK_TIMEOUT = 15.0


def _normalize_road_address(raw: str) -> str:
    """도로명주소에서 괄호 이후를 제거하고 정규화한다."""
    idx = raw.find("(")
    base = raw[:idx] if idx != -1 else raw
    return base.strip()


async def find_fallback_address_params(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> LedgerAddressParams | None:
    """
    표제부 0건일 때 같은 본번 내 ji ±10 범위에서 도로명주소가 일치하는 필지를 탐색한다.

    Input:
        address_params (LedgerAddressParams): 원본 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 공공데이터포털 API 서비스 키

    Output:
        LedgerAddressParams | None: 일치하는 필지의 주소 파라미터. 없으면 None

    Description:
        ji를 가까운 순서(±1, ±2, ... ±10)로 탐색하여 표제부 응답의
        newPlatPlc가 원본 도로명주소와 일치하는 첫 번째 필지를 반환한다.
    """
    original_ji = int((address_params.sub_address_no or "0"))
    target_road = _normalize_road_address(address_params.road_address)

    logger.info(
        "주변 필지 fallback 시작: bun=%s, ji=%s, road_address=%s",
        address_params.main_address_no,
        address_params.sub_address_no,
        target_road,
    )

    for offset in range(1, _FALLBACK_JI_RANGE + 1):
        for candidate_ji in (original_ji + offset, original_ji - offset):
            if candidate_ji < 0:
                continue

            candidate_params = LedgerAddressParams(
                b_code=address_params.b_code,
                main_address_no=address_params.main_address_no,
                sub_address_no=str(candidate_ji),
                mountain_yn=address_params.mountain_yn,
                road_address=address_params.road_address,
            )

            try:
                raw = await _call_ledger_api(
                    url=TITLE_INFO_URL,
                    api_name="건축물대장 표제부(fallback)",
                    address_params=candidate_params,
                    http_client=http_client,
                    service_key=service_key,
                )
            except InternalServerErrorException:
                continue

            items = _extract_items(raw)
            if not items:
                continue

            for item in items:
                item_road = _normalize_road_address(str(item.get("newPlatPlc") or ""))
                if item_road == target_road:
                    logger.info(
                        "주변 필지 fallback 성공: 원본 ji=%s -> 발견 ji=%s",
                        original_ji,
                        candidate_ji,
                    )
                    return candidate_params

    logger.info("주변 필지 fallback 실패: 범위 내 일치 필지 없음")
    return None


# ---------------------------------------------------------------------------
# 전유공용면적 API — 전용면적(㎡) 조회
# ---------------------------------------------------------------------------

_DONG_HO_STRIP_RE = re.compile(r"[동호\s]+$")

# hoNm 확장 정규화기: 용도/층/지하 접두 변형을 기본형으로 흡수.
# 근거: 전국 4,533 trials에서 baseline 문자 비교 7.50% → extended 100% 매칭.
_HO_USE_PREFIX_RE = re.compile(r"^(?:아파트|오피스텔|상가|주상복합|빌라)\s+")
_HO_FLOOR_PREFIX_RE = re.compile(r"^(?:상가|지하)?\d+층\s*")
_HO_BASEMENT_PREFIX_RE = re.compile(r"^(?:지하|비)(?=\d)")


def _normalize_dong_ho(value: str) -> str:
    """
    동/호 문자열의 접미사("동", "호", 공백)를 제거하여 정규화한다.

    Input:
        value (str): 원본 동/호 문자열 (예: "403호", "A동")

    Output:
        str: 정규화된 문자열 (예: "403", "A")
    """
    return _DONG_HO_STRIP_RE.sub("", value).strip()


def _normalize_ho_nm(value: str) -> str:
    """
    hoNm의 용도/층/지하 접두 변형을 제거한 뒤 동/호 접미사까지 정리한다.

    예: "아파트 1406" → "1406", "9층 903호" → "903", "지하101" → "B101"
    """
    s = (value or "").strip()
    if not s:
        return s
    s = _HO_USE_PREFIX_RE.sub("", s)
    s = _HO_FLOOR_PREFIX_RE.sub("", s)
    s = _HO_BASEMENT_PREFIX_RE.sub("B", s)
    return _DONG_HO_STRIP_RE.sub("", s).strip()


@dataclass
class MatchResult:
    """전유공용 매칭 결과. dong_candidates 존재 시 사용자 재선택 필요."""

    matched: list[dict]
    dong_candidates: list[str]


def _match_exclusive_use_items(
    items: list[dict],
    dong_nm: str | None,
    ho_nm: str | None,
) -> MatchResult:
    """
    전유공용면적 항목 중 동/호가 일치하는 전유부 항목을 반환한다.

    Input:
        items (list[dict]): 전유공용면적 API 응답 항목 목록
        dong_nm (str | None): 동 명칭 (예: "101", "A", "현대그린아파트")
        ho_nm (str | None): 호 명칭 (예: "803", "201호", "아파트 1406")

    Output:
        MatchResult:
          - matched: 최종 매칭된 전유부 항목. 진행 가능할 때만 비어있지 않음.
          - dong_candidates: 호 매칭 결과가 복수이고 dong_nm만으로 좁히지
            못한 경우의 distinct dongNm 목록. 비어있으면 ambiguity 없음.

    Description:
        분기:
        - 호 매칭 0건 → matched=[], candidates=[]
        - 호 매칭 1건 → matched=[item], candidates=[]
        - 호 매칭 ≥2건 & 정확한 dong_nm으로 1건으로 좁혀짐 → 진행
        - 호 매칭 ≥2건 & dong_nm 없음 / dong 필터 후 0건
          → matched=[], candidates=[...]  (프론트에서 재선택 요구)

        hoNm 비교에는 _normalize_ho_nm (용도/층/지하 접두 흡수).
        dongNm 비교에는 _normalize_dong_ho (suffix strip만).
    """
    exclusive_items = [
        item for item in items if str(item.get("exposPubuseGbCd", "")) == "1"
    ]

    if not ho_nm:
        # 호수 미지정: ambiguity 판정 대상 아님. 호출자가 원하는 의미로 해석.
        return MatchResult(matched=exclusive_items, dong_candidates=[])

    norm_ho = _normalize_ho_nm(ho_nm)
    ho_matched = [
        item
        for item in exclusive_items
        if _normalize_ho_nm(item.get("hoNm") or "") == norm_ho
    ]

    if dong_nm:
        norm_dong = _normalize_dong_ho(dong_nm)
        dong_filtered = [
            item
            for item in ho_matched
            if _normalize_dong_ho(item.get("dongNm") or "") == norm_dong
        ]
        if dong_filtered:
            return MatchResult(matched=dong_filtered, dong_candidates=[])
        if ho_matched:
            return MatchResult(
                matched=[],
                dong_candidates=_collect_dong_candidates(ho_matched),
            )

    if len(ho_matched) <= 1:
        return MatchResult(matched=ho_matched, dong_candidates=[])

    # 복수 매칭 + (dong_nm 없음 OR dong 필터 후 0건): 사용자 재선택 필요
    return MatchResult(matched=[], dong_candidates=_collect_dong_candidates(ho_matched))


def _collect_dong_candidates(items: list[dict]) -> list[str]:
    seen: set[str] = set()
    candidates: list[str] = []
    for item in items:
        dn = (item.get("dongNm") or "").strip()
        if dn and dn not in seen:
            seen.add(dn)
            candidates.append(dn)
    return candidates


@dataclass
class ExclusiveAreaResult:
    """전유공용면적 조회 결과.

    dong_candidates가 비어있지 않으면 복수 동에 같은 호가 존재해
    사용자 재선택이 필요한 상태. 이 경우 area는 None.

    matched_dong은 ho가 단일 매칭된 경우 그 item의 dongNm. 사용자가
    dong 미입력 상태였던 경우 프론트에서 주소 상세에 자동 채워넣어
    후속 IROS 발급에서 동일 동 정보를 재사용하도록 돕는다.
    """

    area: float | None
    dong_candidates: list[str]
    matched_dong: str | None = None


async def fetch_exclusive_area(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
    dong_nm: str | None,
    ho_nm: str | None,
) -> ExclusiveAreaResult:
    """
    전유공용면적 API에서 특정 동/호의 전용면적(㎡)을 조회한다.

    Input:
        address_params (LedgerAddressParams): 건축물대장 API 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 공공데이터포털 API 서비스 키
        dong_nm (str | None): 동 명칭 (예: "101", "A")
        ho_nm (str | None): 호 명칭 (예: "803", "201")

    Output:
        ExclusiveAreaResult:
          - area: 전용면적(㎡). 조회 실패/매칭 실패/복수 매칭 시 None
          - dong_candidates: 복수 동에 같은 호가 존재하여 재선택이
            필요한 경우의 후보 동 목록. 그 외에는 빈 리스트.

    Description:
        dongNm은 서버로 보내지 않고 전량 조회 후 클라이언트에서 매칭한다.
        (dongNm을 서버에 보내면 포맷 불일치 시 0건 반환되는 케이스가 있어
        재선택 후보도 못 뽑게 됨.)
        hoNm도 서버에 보내지 않고 클라이언트에서 _normalize_ho_nm으로 매칭.
    """
    if not ho_nm:
        return ExclusiveAreaResult(area=None, dong_candidates=[])

    logger.info(
        "전유공용면적 조회: sigunguCd=%s bjdongCd=%s dong=%s ho=%s",
        address_params.b_code[:5],
        address_params.b_code[5:],
        dong_nm,
        ho_nm,
    )

    items = await _fetch_exclusive_use_items(
        address_params=address_params,
        http_client=http_client,
        service_key=service_key,
    )
    result = _match_exclusive_use_items(items, dong_nm, ho_nm)

    if result.dong_candidates:
        logger.info(
            "전유공용면적 동 재선택 필요: dong=%s ho=%s candidates=%s",
            dong_nm,
            ho_nm,
            result.dong_candidates,
        )
        return ExclusiveAreaResult(area=None, dong_candidates=result.dong_candidates)

    if result.matched:
        matched_dong = (result.matched[0].get("dongNm") or "").strip() or None
        try:
            value = float(result.matched[0]["area"])
            area = value if value > 0 else None
            return ExclusiveAreaResult(
                area=area,
                dong_candidates=[],
                matched_dong=matched_dong,
            )
        except (KeyError, ValueError, TypeError):
            logger.warning("전유공용면적 area 파싱 실패: %s", result.matched[0])
            return ExclusiveAreaResult(
                area=None,
                dong_candidates=[],
                matched_dong=matched_dong,
            )

    logger.info("전유공용면적 매칭 실패: dong=%s ho=%s", dong_nm, ho_nm)
    return ExclusiveAreaResult(area=None, dong_candidates=[])


async def _fetch_exclusive_use_items(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> list[dict]:
    """
    전유공용면적 API는 numOfRows를 크게 보내도 100건까지만 내려오는
    경우가 있어 totalCount 기준으로 모든 페이지를 수집한다.
    """
    base_params = _build_common_params(address_params, service_key)
    items: list[dict] = []
    total_count: int | None = None
    page_no = 1

    while page_no <= EXCLUSIVE_USE_MAX_PAGES:
        params = {
            **base_params,
            "numOfRows": EXCLUSIVE_USE_PAGE_SIZE,
            "pageNo": page_no,
        }

        try:
            response = await http_client.get(
                EXCLUSIVE_USE_URL,
                params=params,
                timeout=BUILDING_LEDGER_TIMEOUT,
            )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError):
            logger.warning("전유공용면적 API 호출 실패: page=%s", page_no)
            return []

        body = (data.get("response") or {}).get("body") or {}
        if total_count is None:
            raw_total_count = body.get("totalCount")
            try:
                total_count = int(raw_total_count)
            except (TypeError, ValueError):
                logger.warning(
                    "전유공용면적 API totalCount 파싱 실패: %s", raw_total_count
                )
                return []

        page_items = _extract_items(data)
        if not page_items:
            break

        items.extend(page_items)
        if total_count <= len(items):
            break

        page_no += 1

    if total_count is not None and total_count > len(items):
        logger.warning(
            "전유공용면적 API 페이지 수집 불완전: total=%s collected=%s",
            total_count,
            len(items),
        )
        return []

    return items
