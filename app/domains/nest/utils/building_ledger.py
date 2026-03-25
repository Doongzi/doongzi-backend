"""건축물대장 API 조회 및 주택유형 매핑 유틸리티.

JUSO 검색 API로 지번 정보를 해석한 뒤 건축물대장 표제부 API를 호출하고,
응답의 mainPurpsCdNm / etcPurps를 기반으로 PropertyTypeEnum을 결정한다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

from app.core.exceptions import InternalServerErrorException
from app.models.enums import PropertyTypeEnum

logger = logging.getLogger("nest.building_ledger")

JUSO_SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
BUILDING_LEDGER_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
FLOOR_OUTLINE_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrFlrOulnInfo"
EXCLUSIVE_USE_URL = (
    "http://apis.data.go.kr/1613000/BldRgstHubService/getBrExposPubuseAreaInfo"
)
JUSO_TIMEOUT = 10.0
BUILDING_LEDGER_TIMEOUT = 30.0

# 상세주소에서 동/호를 추출하기 위한 정규표현식
_DONG_RE = re.compile(r"(?P<dong>[가-힣0-9A-Za-z-]+)\s*동")
_HO_RE = re.compile(r"(?P<ho>[0-9A-Za-z-]+)\s*호")


@dataclass(frozen=True)
class LedgerAddressParams:
    """건축물대장 API 호출에 필요한 주소 파라미터.

    Fields:
        b_code: 법정동코드 10자리 (JUSO API admCd)
        main_address_no: 지번 본번 (JUSO API lnbrMnnm)
        sub_address_no: 지번 부번 (JUSO API lnbrSlno)
        mountain_yn: 산 여부 (JUSO API mtYn, "0"=대지 / "1"=산)
        road_address: 표시용 도로명주소
    """

    b_code: str
    main_address_no: str
    sub_address_no: str
    mountain_yn: str
    road_address: str


async def resolve_address_for_ledger(
    address_road: str,
    http_client: httpx.AsyncClient,
    juso_api_key: str,
) -> LedgerAddressParams:
    """도로명주소를 건축물대장 API 파라미터로 변환한다.

    Input:
        address_road (str): 도로명 주소
        http_client (httpx.AsyncClient): HTTP 클라이언트
        juso_api_key (str): JUSO 검색 API 키

    Output:
        LedgerAddressParams: 건축물대장 API 호출에 필요한 주소 파라미터

    Exception:
        InternalServerErrorException(500): JUSO API 호출 실패 또는 결과 없음
    """
    params = {
        "confmKey": juso_api_key,
        "keyword": address_road,
        "resultType": "json",
        "countPerPage": "1",
        "currentPage": "1",
    }

    try:
        resp = await http_client.get(
            JUSO_SEARCH_URL, params=params, timeout=JUSO_TIMEOUT
        )
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise InternalServerErrorException("주소 조회에 실패했습니다.") from exc

    results = data.get("results", {})
    common = results.get("common", {})
    if str(common.get("errorCode", "0")) != "0":
        raise InternalServerErrorException("주소 API 응답 오류입니다.")

    juso_list = results.get("juso", [])
    if not juso_list:
        raise InternalServerErrorException("주소 검색 결과가 없습니다.")

    first = juso_list[0]
    return LedgerAddressParams(
        b_code=first.get("admCd", ""),
        main_address_no=first.get("lnbrMnnm", "0"),
        sub_address_no=first.get("lnbrSlno", "0"),
        mountain_yn=first.get("mtYn", "0"),
        road_address=first.get("roadAddr", address_road),
    )


async def call_building_ledger(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> dict:
    """건축물대장 표제부 API를 호출하여 원본 응답을 반환한다.

    Input:
        address_params (LedgerAddressParams): JUSO API로 해석된 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 건축물대장 API 서비스 키

    Output:
        dict: 건축물대장 API 원본 응답

    Exception:
        InternalServerErrorException(500): API 호출 실패 또는 응답 파싱 실패

    Description:
        b_code 앞 5자리 → sigunguCd, 뒤 5자리 → bjdongCd.
        JUSO API의 mtYn("0"=대지/"1"=산)을 platGbCd에 그대로 전달한다.
        (reference의 building_ledger_client.py는 카카오 API 기반이라
         "Y"/"N" → "1"/"0" 변환을 하지만, 본 구현은 JUSO API 기반.)
    """
    b_code = address_params.b_code
    sigungu_cd = b_code[:5]
    bjdong_cd = b_code[5:]
    bun = address_params.main_address_no.zfill(4)
    ji = (address_params.sub_address_no or "0").zfill(4)

    params = {
        "serviceKey": service_key,
        "sigunguCd": sigungu_cd,
        "bjdongCd": bjdong_cd,
        "platGbCd": address_params.mountain_yn,
        "bun": bun,
        "ji": ji,
        "_type": "json",
        "numOfRows": 100,
        "pageNo": 1,
    }

    logger.info(
        "건축물대장 조회: sigunguCd=%s bjdongCd=%s bun=%s ji=%s",
        sigungu_cd,
        bjdong_cd,
        bun,
        ji,
    )

    try:
        resp = await http_client.get(
            BUILDING_LEDGER_URL,
            params=params,
            timeout=BUILDING_LEDGER_TIMEOUT,
        )
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise InternalServerErrorException(
            "건축물대장 API 호출에 실패했습니다."
        ) from exc

    try:
        return resp.json()
    except Exception as exc:
        raise InternalServerErrorException(
            "건축물대장 응답 파싱에 실패했습니다."
        ) from exc


_RESIDENTIAL_KEYWORDS = (
    "아파트",
    "다세대",
    "오피스텔",
    "도시형생활주택",
    "연립",
    "다가구",
    "주택",
)


def _extract_title_item(raw_response: dict) -> dict:
    """건축물대장 표제부 응답에서 주동 item을 추출한다.

    Output:
        dict: 주동으로 판단되는 표제부 item

    Exception:
        InternalServerErrorException: 응답에 항목이 없는 경우

    Description:
        대단지 아파트 등은 표제부에 부속건물(어린이집, 경비실 등)이
        items[0]으로 올라오는 경우가 있다.
        1) etcPurps에 주거 관련 키워드가 포함된 항목을 우선 선택
        2) 없으면 지상 층수(grndFlrCnt)가 가장 높은 항목 선택
        3) 그래도 없으면 items[0] 반환
    """
    try:
        items = raw_response["response"]["body"]["items"]["item"]
    except (KeyError, TypeError) as exc:
        raise InternalServerErrorException(
            "건축물대장 응답에 항목이 없습니다."
        ) from exc

    if isinstance(items, dict):
        items = [items]
    if not items:
        raise InternalServerErrorException("건축물대장 응답에 항목이 없습니다.")

    if len(items) == 1:
        return items[0]

    # 1) etcPurps에 주거 키워드가 있는 항목 우선
    for item in items:
        etc_purps = (item.get("etcPurps") or "").strip()
        if any(kw in etc_purps for kw in _RESIDENTIAL_KEYWORDS):
            return item

    # 2) 지상 층수가 가장 높은 항목 (부속건물은 대체로 저층)
    def _floor_count(item: dict) -> int:
        try:
            return int(item.get("grndFlrCnt") or 0)
        except (ValueError, TypeError):
            return 0

    return max(items, key=_floor_count)


# 층별개요 추가 확인이 필요한 경우의 sentinel
_NEEDS_FLOOR_CHECK = "NEEDS_FLOOR_CHECK"


def _resolve_from_title(item: dict) -> PropertyTypeEnum | str | None:
    """표제부 item 하나로 주택유형을 결정한다.

    Output:
        PropertyTypeEnum: 확정된 주택유형
        None: 업무시설 집합건물로 층별개요 오피스텔 확인 필요
        _NEEDS_FLOOR_CHECK: 공동주택 복합용도로 층별개요 오피스텔 확인 필요

    Description:
        매핑 규칙:
        - 공동주택 + "아파트" (오피스텔 없음) → APARTMENT
        - 공동주택 + "아파트" + "오피스텔" 동시 → 층별개요 확인 필요 (_NEEDS_FLOOR_CHECK)
        - 공동주택 + "다세대"/"도시형생활주택"/"연립" + "오피스텔" 동시 → 층별개요 확인 필요
        - 공동주택 + "다세대"/"도시형생활주택"/"연립" (오피스텔 없음) → VILLA
        - 공동주택 + 모호 → 5층 이상 APARTMENT / 4층 이하 VILLA
        - 업무시설 + "오피스텔" → OFFICETEL
        - 업무시설 + 집합건물 + "오피스텔" 없음 → None (층별개요 확인 필요)
        - 업무시설 + 일반건축물 → OTHERS
        - 단독주택 + "다가구" → MULTI_FAMILY
        - 단독주택 + else → DETACHED
        - 그 외 → OTHERS
    """
    main_purps = (item.get("mainPurpsCdNm") or "").strip()
    etc_purps = (item.get("etcPurps") or "").strip()
    regstr_gb = (item.get("regstrGbCdNm") or "").strip()

    grnd_flr_cnt = item.get("grndFlrCnt", 0)
    try:
        grnd_flr_cnt = int(grnd_flr_cnt)
    except (ValueError, TypeError):
        grnd_flr_cnt = 0

    has_officetel = "오피스텔" in etc_purps

    if main_purps == "공동주택":
        # 아파트 키워드
        if "아파트" in etc_purps:
            if has_officetel:
                return _NEEDS_FLOOR_CHECK  # 주상복합: 아파트+오피스텔 혼재
            return PropertyTypeEnum.APARTMENT

        # 다세대/도시형/연립 키워드
        if (
            "다세대" in etc_purps
            or "도시형생활주택" in etc_purps
            or "연립" in etc_purps
        ):
            if has_officetel:
                return _NEEDS_FLOOR_CHECK  # 복합용도: 다세대+오피스텔 혼재
            return PropertyTypeEnum.VILLA

        # 키워드 없음 → 층수 기반 (건축법 시행령: 5층 이상 = 아파트)
        return (
            PropertyTypeEnum.APARTMENT if grnd_flr_cnt >= 5 else PropertyTypeEnum.VILLA
        )

    if main_purps == "업무시설":
        if has_officetel:
            return PropertyTypeEnum.OFFICETEL
        if regstr_gb == "집합":
            return None  # 전유부 확인 필요
        return PropertyTypeEnum.OTHERS

    if main_purps == "단독주택":
        if "다가구" in etc_purps:
            return PropertyTypeEnum.MULTI_FAMILY
        return PropertyTypeEnum.DETACHED

    return PropertyTypeEnum.OTHERS


async def _check_officetel_by_floor_outline(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
    floor_no: int | None,
) -> bool:
    """층별개요 API에서 오피스텔 층 존재 여부를 확인한다.

    Input:
        address_params (LedgerAddressParams): 건축물대장 API 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 건축물대장 API 서비스 키
        floor_no (int | None): 확인할 층 번호 (양수=지상, 음수=지하, None=전체 확인)

    Output:
        bool: 해당 층(또는 전체)에 오피스텔 용도가 있으면 True

    Description:
        층별개요는 건물 층수만큼만 결과가 나오므로(통상 수십 건) 전체 조회해도 안전.
        floor_no가 있으면 해당 층만 필터링하여 용도를 확인.
        floor_no < 0이면 지하층(flrGbCdNm="지하"), 양수면 지상층으로 필터링.
    """
    b_code = address_params.b_code
    params = {
        "serviceKey": service_key,
        "sigunguCd": b_code[:5],
        "bjdongCd": b_code[5:],
        "platGbCd": address_params.mountain_yn,
        "bun": address_params.main_address_no.zfill(4),
        "ji": (address_params.sub_address_no or "0").zfill(4),
        "_type": "json",
        "numOfRows": 100,
        "pageNo": 1,
    }

    logger.info(
        "층별개요 오피스텔 확인: sigunguCd=%s bjdongCd=%s floor_no=%s",
        b_code[:5],
        b_code[5:],
        floor_no,
    )

    try:
        resp = await http_client.get(
            FLOOR_OUTLINE_URL, params=params, timeout=BUILDING_LEDGER_TIMEOUT
        )
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise InternalServerErrorException("층별개요 API 호출에 실패했습니다.") from exc

    try:
        items = data["response"]["body"]["items"]["item"]
    except (KeyError, TypeError):
        return False

    if isinstance(items, dict):
        items = [items]

    if floor_no is not None:
        is_basement = floor_no < 0
        abs_floor = abs(floor_no)
        items = [
            i
            for i in items
            if int(i.get("flrNo") or 0) == abs_floor
            and (i.get("flrGbCdNm") == "지하") == is_basement
        ]

    return any(
        (item.get("mainPurpsCdNm") or "").strip() == "오피스텔" for item in items
    )


async def _check_exclusive_use_area(
    address_params: LedgerAddressParams,
    http_client: httpx.AsyncClient,
    service_key: str,
    dong_nm: str | None,
    ho_nm: str | None,
) -> PropertyTypeEnum | None:
    """전유부 API로 특정 동/호의 용도를 확인하여 주택유형을 반환한다.

    Input:
        address_params (LedgerAddressParams): 건축물대장 API 주소 파라미터
        http_client (httpx.AsyncClient): HTTP 클라이언트
        service_key (str): 건축물대장 API 서비스 키
        dong_nm (str | None): 동 명칭 (예: "101", "A")
        ho_nm (str | None): 호 명칭 (예: "803", "201")

    Output:
        PropertyTypeEnum: 전유부에서 확인된 주택유형
        None: 전유부 조회 실패 또는 결과 없음 (fallback 필요)

    Description:
        전유부(getBrExposPubuseAreaInfo)는 집합건물의 개별 호수 정보를 제공.
        API의 dongNm/hoNm 파라미터 필터링은 건물마다 "403" vs "403호" 등
        표기가 달라 누락이 발생하므로, 전체 조회 후 로컬에서 정규화 매칭한다.
    """
    if not dong_nm and not ho_nm:
        return None

    b_code = address_params.b_code
    params: dict = {
        "serviceKey": service_key,
        "sigunguCd": b_code[:5],
        "bjdongCd": b_code[5:],
        "platGbCd": address_params.mountain_yn,
        "bun": address_params.main_address_no.zfill(4),
        "ji": (address_params.sub_address_no or "0").zfill(4),
        "_type": "json",
        "numOfRows": 100,
        "pageNo": 1,
    }

    logger.info(
        "전유부 조회: sigunguCd=%s bjdongCd=%s dong=%s ho=%s",
        b_code[:5],
        b_code[5:],
        dong_nm,
        ho_nm,
    )

    try:
        resp = await http_client.get(
            EXCLUSIVE_USE_URL, params=params, timeout=BUILDING_LEDGER_TIMEOUT
        )
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        logger.warning("전유부 API 호출 실패, fallback으로 진행")
        return None

    try:
        items = data["response"]["body"]["items"]["item"]
    except (KeyError, TypeError):
        return None

    if isinstance(items, dict):
        items = [items]
    if not items:
        return None

    # 로컬 필터링: API 데이터에 "403호" vs "403" 혼재하므로 접미사 제거 후 비교
    def _strip_suffix(val: str) -> str:
        return val.rstrip("동호 ")

    matched = items
    if ho_nm:
        norm_ho = _strip_suffix(ho_nm)
        matched = [i for i in items if _strip_suffix(i.get("hoNm") or "") == norm_ho]
    if dong_nm and matched:
        norm_dong = _strip_suffix(dong_nm)
        dong_filtered = [
            i for i in matched if _strip_suffix(i.get("dongNm") or "") == norm_dong
        ]
        if dong_filtered:
            matched = dong_filtered

    if not matched:
        return None

    # 매칭된 항목의 용도로 판별
    main_purps = (matched[0].get("mainPurpsCdNm") or "").strip()
    etc_purps = (matched[0].get("etcPurps") or "").strip()

    if main_purps == "오피스텔" or "오피스텔" in etc_purps:
        return PropertyTypeEnum.OFFICETEL
    if main_purps in ("아파트", "공동주택") or "아파트" in etc_purps:
        return PropertyTypeEnum.APARTMENT
    if "다세대" in etc_purps or "도시형생활주택" in etc_purps or "연립" in etc_purps:
        return PropertyTypeEnum.VILLA

    return None  # 판별 불가 → fallback


def parse_dong_ho(address_detail: str | None) -> tuple[str | None, str | None]:
    """상세주소 문자열에서 동/호를 추출한다.

    Input:
        address_detail (str | None): 상세 주소 (예: "101동 3층 303호")

    Output:
        tuple[str | None, str | None]: (동 명칭, 호 명칭)
    """
    if not address_detail:
        return None, None

    dong_match = _DONG_RE.search(address_detail)
    ho_match = _HO_RE.search(address_detail)

    dong_nm = dong_match.group("dong") if dong_match else None
    ho_nm = ho_match.group("ho") if ho_match else None

    return dong_nm, ho_nm


async def fetch_and_resolve_property_type(
    address_road: str,
    http_client: httpx.AsyncClient,
    juso_api_key: str,
    service_key: str,
    floor_no: int | None = None,
    address_detail: str | None = None,
) -> tuple[PropertyTypeEnum, dict]:
    """도로명주소로 건축물대장을 조회하고 주택유형을 결정한다.

    Input:
        address_road (str): 도로명 주소
        http_client (httpx.AsyncClient): HTTP 클라이언트
        juso_api_key (str): JUSO 검색 API 키
        service_key (str): 건축물대장 API 서비스 키
        floor_no (int | None): 층 번호 (양수=지상, 음수=지하, None=전체 확인)
            주소 검증 단계에서 추출한 값. 층별개요 API 오피스텔 판별 시 사용.
        address_detail (str | None): 상세 주소 (예: "101동 3층 303호")
            동/호를 파싱하여 전유부 API로 정확한 호수 용도를 확인할 때 사용.

    Output:
        tuple[PropertyTypeEnum, dict]: (매핑된 주택유형, 건축물대장 표제부 원본 응답)

    Exception:
        InternalServerErrorException(500): API 호출 실패

    Description:
        1. 표제부 조회 → _resolve_from_title로 1차 유형 판별
        2. 확정 불가 시 추가 확인:
           a) 공동주택+오피스텔 복합 (_NEEDS_FLOOR_CHECK):
              전유부(동/호) → 층별개요(floor_no) → 표제부 etcPurps fallback
           b) 업무시설+집합 (None):
              층별개요(floor_no) → OFFICETEL 또는 OTHERS
    """
    address_params = await resolve_address_for_ledger(
        address_road, http_client, juso_api_key
    )
    raw_response = await call_building_ledger(address_params, http_client, service_key)

    item = _extract_title_item(raw_response)
    resolved = _resolve_from_title(item)

    if resolved is None:
        # 업무시설 + 집합건물 → 층별개요에서 오피스텔 확인
        if await _check_officetel_by_floor_outline(
            address_params, http_client, service_key, floor_no
        ):
            property_type = PropertyTypeEnum.OFFICETEL
        else:
            property_type = PropertyTypeEnum.OTHERS

    elif resolved == _NEEDS_FLOOR_CHECK:
        # 공동주택 + 오피스텔 복합용도
        # 1순위: 전유부 API (동/호 단위 → 가장 정확)
        dong_nm, ho_nm = parse_dong_ho(address_detail)
        exclusive_result = await _check_exclusive_use_area(
            address_params, http_client, service_key, dong_nm, ho_nm
        )

        if exclusive_result is not None:
            property_type = exclusive_result
        # 2순위: 층별개요 API (층 단위)
        elif floor_no is not None and await _check_officetel_by_floor_outline(
            address_params, http_client, service_key, floor_no
        ):
            property_type = PropertyTypeEnum.OFFICETEL
        else:
            # 3순위: 표제부 etcPurps 기반 재판별
            etc_purps = (item.get("etcPurps") or "").strip()
            grnd_flr_cnt = item.get("grndFlrCnt", 0)
            try:
                grnd_flr_cnt = int(grnd_flr_cnt)
            except (ValueError, TypeError):
                grnd_flr_cnt = 0

            if "아파트" in etc_purps:
                property_type = PropertyTypeEnum.APARTMENT
            elif (
                "다세대" in etc_purps
                or "도시형생활주택" in etc_purps
                or "연립" in etc_purps
            ):
                property_type = PropertyTypeEnum.VILLA
            else:
                property_type = (
                    PropertyTypeEnum.APARTMENT
                    if grnd_flr_cnt >= 5
                    else PropertyTypeEnum.VILLA
                )
    else:
        property_type = resolved  # type: ignore[assignment]

    return property_type, raw_response
