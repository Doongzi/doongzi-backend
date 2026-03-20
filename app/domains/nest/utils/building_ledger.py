"""건축물대장 API 조회 및 주택유형 매핑 유틸리티.

JUSO 검색 API로 지번 정보를 해석한 뒤 건축물대장 표제부 API를 호출하고,
응답의 mainPurpsCdNm / etcPurps를 기반으로 PropertyTypeEnum을 결정한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from app.domains.nest.exceptions import (
    NestBuildingLedgerException,
    NestNonResidentialException,
)
from app.models.enums import PropertyTypeEnum

logger = logging.getLogger("nest.building_ledger")

JUSO_SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
BUILDING_LEDGER_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
FLOOR_OUTLINE_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrFlrOulnInfo"
JUSO_TIMEOUT = 10.0
BUILDING_LEDGER_TIMEOUT = 30.0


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
        NestBuildingLedgerException(500): JUSO API 호출 실패 또는 결과 없음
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
        raise NestBuildingLedgerException("주소 조회에 실패했습니다.") from exc

    results = data.get("results", {})
    common = results.get("common", {})
    if str(common.get("errorCode", "0")) != "0":
        raise NestBuildingLedgerException("주소 API 응답 오류입니다.")

    juso_list = results.get("juso", [])
    if not juso_list:
        raise NestBuildingLedgerException("주소 검색 결과가 없습니다.")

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
        NestBuildingLedgerException(500): API 호출 실패 또는 응답 파싱 실패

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
        "numOfRows": 10,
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
        raise NestBuildingLedgerException(
            "건축물대장 API 호출에 실패했습니다."
        ) from exc

    try:
        return resp.json()
    except Exception as exc:
        raise NestBuildingLedgerException(
            "건축물대장 응답 파싱에 실패했습니다."
        ) from exc


def _extract_title_item(raw_response: dict) -> dict:
    """건축물대장 표제부 응답에서 첫 번째 item을 추출한다."""
    try:
        items = raw_response["response"]["body"]["items"]["item"]
    except (KeyError, TypeError) as exc:
        raise NestBuildingLedgerException("건축물대장 응답에 항목이 없습니다.") from exc

    if isinstance(items, dict):
        items = [items]
    if not items:
        raise NestBuildingLedgerException("건축물대장 응답에 항목이 없습니다.")
    return items[0]


def _resolve_from_title(item: dict) -> PropertyTypeEnum | None:
    """표제부 item 하나로 주택유형을 결정한다.

    Output:
        PropertyTypeEnum: 확정된 주택유형
        None: 업무시설 집합건물로 전유부 추가 확인이 필요한 경우

    Exception:
        NestNonResidentialException(400): 주거용으로 볼 수 없는 건축물

    Description:
        매핑 규칙:
        - 공동주택 + "아파트" → APARTMENT
        - 공동주택 + "다세대"/"도시형생활주택"/"연립" → VILLA
        - 공동주택 + 모호 → 5층 이상이면 APARTMENT, 4층 이하면 VILLA
        - 업무시설 + etcPurps에 "오피스텔" → OFFICETEL
        - 업무시설 + 집합건물 + etcPurps에 "오피스텔" 없음 → None (전유부 확인 필요)
        - 업무시설 + 일반건축물 → NestNonResidentialException
        - 단독주택 + "다가구" → MULTI_FAMILY
        - 단독주택 + else → DETACHED
        - 그 외 → NestNonResidentialException
    """
    main_purps = (item.get("mainPurpsCdNm") or "").strip()
    etc_purps = (item.get("etcPurps") or "").strip()
    regstr_gb = (item.get("regstrGbCdNm") or "").strip()

    grnd_flr_cnt = item.get("grndFlrCnt", 0)
    try:
        grnd_flr_cnt = int(grnd_flr_cnt)
    except (ValueError, TypeError):
        grnd_flr_cnt = 0

    if main_purps == "공동주택":
        if "아파트" in etc_purps:
            return PropertyTypeEnum.APARTMENT
        if (
            "다세대" in etc_purps
            or "도시형생활주택" in etc_purps
            or "연립" in etc_purps
        ):
            return PropertyTypeEnum.VILLA
        return (
            PropertyTypeEnum.APARTMENT if grnd_flr_cnt >= 5 else PropertyTypeEnum.VILLA
        )

    if main_purps == "업무시설":
        if "오피스텔" in etc_purps:
            return PropertyTypeEnum.OFFICETEL
        if regstr_gb == "집합":
            return None  # 전유부 확인 필요
        raise NestNonResidentialException()

    if main_purps == "단독주택":
        if "다가구" in etc_purps:
            return PropertyTypeEnum.MULTI_FAMILY
        return PropertyTypeEnum.DETACHED

    raise NestNonResidentialException()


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
        raise NestBuildingLedgerException("층별개요 API 호출에 실패했습니다.") from exc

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
            i for i in items
            if int(i.get("flrNo") or 0) == abs_floor
            and (i.get("flrGbCdNm") == "지하") == is_basement
        ]

    return any(
        (item.get("mainPurpsCdNm") or "").strip() == "오피스텔" for item in items
    )


async def fetch_and_resolve_property_type(
    address_road: str,
    http_client: httpx.AsyncClient,
    juso_api_key: str,
    service_key: str,
    floor_no: int | None = None,
) -> tuple[PropertyTypeEnum, dict]:
    """도로명주소로 건축물대장을 조회하고 주택유형을 결정한다.

    Input:
        address_road (str): 도로명 주소
        http_client (httpx.AsyncClient): HTTP 클라이언트
        juso_api_key (str): JUSO 검색 API 키
        service_key (str): 건축물대장 API 서비스 키
        floor_no (int | None): 층 번호 (양수=지상, 음수=지하, None=전체 확인)
            주소 검증 단계에서 추출한 값. 업무시설 집합건물 오피스텔 판별 시 사용.

    Output:
        tuple[PropertyTypeEnum, dict]: (매핑된 주택유형, 건축물대장 표제부 원본 응답)

    Exception:
        NestBuildingLedgerException(500): API 호출 실패
        NestNonResidentialException(400): 비주거용 건축물

    Description:
        1. 표제부 조회 → _resolve_from_title로 유형 판별
        2. 업무시설 집합건물이면 층별개요 추가 조회로 오피스텔 여부 확정.
           floor_no가 있으면 해당 층만, 없으면 전체에서 오피스텔 용도 확인.
    """
    address_params = await resolve_address_for_ledger(
        address_road, http_client, juso_api_key
    )
    raw_response = await call_building_ledger(address_params, http_client, service_key)

    item = _extract_title_item(raw_response)
    property_type = _resolve_from_title(item)

    if property_type is None:
        # 업무시설 + 집합건물 → 층별개요에서 해당 층 오피스텔 용도 확인
        if not await _check_officetel_by_floor_outline(
            address_params, http_client, service_key, floor_no
        ):
            raise NestNonResidentialException()
        property_type = PropertyTypeEnum.OFFICETEL

    return property_type, raw_response
