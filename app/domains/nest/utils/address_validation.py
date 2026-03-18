from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.domains.nest.exceptions import (
    NestAddressDetailValidationException,
    NestAddressProviderException,
    NestAddressValidationException,
)
from app.domains.nest.schemas import DaumPostcodeAddressPayload

JUSO_SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
JUSO_DETAIL_URL = "https://business.juso.go.kr/addrlink/addrDetailApi.do"
JUSO_TIMEOUT = 10.0

_SPACE_RE = re.compile(r"\s+")
_DONG_RE = re.compile(r"(?P<dong>[가-힣0-9A-Za-z-]+)\s*동")
_FLOOR_RE = re.compile(
    r"(?P<floor>B\s*\d+|지하\s*\d+|\d+)\s*층",
    re.IGNORECASE,
)
_HO_RE = re.compile(r"(?P<ho>[0-9A-Za-z-]+)\s*호")


@dataclass(frozen=True)
class ResolvedRoadAddress:
    """행정안전부 도로명주소 검색 API 응답에서 추출한 도로명 주소 정보."""

    road_address: str
    jibun_address: str | None
    zonecode: str | None
    adm_cd: str
    rn_mgt_sn: str
    udrt_yn: str
    buld_mnnm: str
    buld_slno: str
    bd_mgt_sn: str | None
    building_name: str | None


@dataclass(frozen=True)
class DetailAddressCandidate:
    """행정안전부 상세주소 API 응답에서 추출한 동/층/호 후보."""

    dong_name: str | None
    floor_name: str | None
    ho_name: str | None


@dataclass(frozen=True)
class ParsedDetailAddress:
    """사용자 입력 상세 주소를 정규표현식으로 파싱한 결과."""

    original: str
    normalized: str
    dong: str | None
    floor: str | None
    ho: str | None

    @property
    def has_any_component(self) -> bool:
        """동/층/호 중 하나라도 파싱된 값이 있는지 반환합니다."""
        return any([self.dong, self.floor, self.ho])


@dataclass(frozen=True)
class ValidatedNestAddress:
    """검증 완료된 둥지 주소 데이터."""

    road_address: str
    jibun_address: str | None
    zonecode: str | None
    building_name: str | None
    address_detail: str | None
    full_address: str
    detail_validated: bool
    dong: str | None
    floor: str | None
    ho: str | None
    adm_cd: str
    rn_mgt_sn: str
    udrt_yn: str
    buld_mnnm: str
    buld_slno: str
    bd_mgt_sn: str | None


class NestJusoAddressValidator:
    """행정안전부 도로명주소 API를 활용한 둥지 주소 검증기."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        search_api_key: str,
        detail_api_key: str,
    ) -> None:
        self.http_client = http_client
        self.search_api_key = search_api_key
        self.detail_api_key = detail_api_key

    async def validate(
        self,
        selected_address: DaumPostcodeAddressPayload,
        address_detail: str | None,
    ) -> ValidatedNestAddress:
        """
        다음 우편번호 팝업 선택 주소를 행정안전부 API로 검증합니다.

        Input:
            selected_address (DaumPostcodeAddressPayload): 다음 우편번호 팝업에서 선택한 주소
            address_detail (str | None): 사용자 입력 상세 주소 (동/층/호 등)

        Output:
            ValidatedNestAddress: 검증 및 정규화가 완료된 주소 데이터

        Exception:
            NestAddressValidationException(400): 선택 주소가 행정안전부 검색 결과와 불일치할 경우
            NestAddressDetailValidationException(400): 상세 주소가 행정안전부 결과에 없을 경우
            NestAddressProviderException(500): 행정안전부 API 호출 실패 시

        Description:
            1) 선택 주소를 도로명주소 검색 API로 검증 (도로명, 우편번호 일치 확인)
            2) 건물의 상세주소 데이터 존재 여부를 확인
            3) 상세주소 데이터가 있는 건물 → 동/층/호 입력 필수, 행안부 교차 검증
            4) 상세주소 데이터가 없는 건물 (단독주택 등) → 상세주소 없이 통과
        """
        popup_road_address = _clean_text(selected_address.road_address)
        search_keyword = popup_road_address or _clean_text(selected_address.address)
        if not search_keyword:
            raise NestAddressValidationException("팝업에서 선택된 주소가 필요합니다.")

        resolved = await self.search_road_address(search_keyword)

        if popup_road_address and not _same_text(
            popup_road_address, resolved.road_address
        ):
            raise NestAddressValidationException(
                "선택한 도로명 주소가 행정안전부 검색 결과와 일치하지 않습니다."
            )

        popup_zonecode = _clean_text(selected_address.zonecode)
        if popup_zonecode and resolved.zonecode and popup_zonecode != resolved.zonecode:
            raise NestAddressValidationException(
                "선택한 우편번호가 행정안전부 검색 결과와 일치하지 않습니다."
            )

        # --- 건물 상세주소 데이터 존재 여부 확인 ---
        detail_text = _clean_text(address_detail)

        dong_candidates = await self.search_detail_addresses(
            resolved=resolved,
            search_type="dong",
        )
        available_dongs = [
            candidate.dong_name for candidate in dong_candidates if candidate.dong_name
        ]

        building_has_detail = bool(available_dongs)
        if not building_has_detail:
            floorho_probe = await self.search_detail_addresses(
                resolved=resolved,
                search_type="floorho",
            )
            building_has_detail = bool(floorho_probe)

        # --- 상세주소 데이터가 없는 건물 (단독주택, 원룸 등) ---
        if not building_has_detail:
            if detail_text:
                raise NestAddressDetailValidationException(
                    "이 건물에는 등록된 상세 주소(동/층/호) 정보가 없습니다."
                )
            return self._build_validated_address(
                resolved=resolved,
                address_detail=None,
                detail_validated=True,
                dong=None,
                floor=None,
                ho=None,
            )

        # --- 상세주소 데이터가 있는 건물 → 입력 필수 ---
        if not detail_text:
            raise NestAddressDetailValidationException(
                "이 건물에는 상세 주소(동/층/호) 입력이 필요합니다."
            )

        parsed_detail = _parse_detail_address(detail_text)
        if not parsed_detail.has_any_component:
            raise NestAddressDetailValidationException(
                "상세 주소에서 동, 층, 호를 인식할 수 없습니다. 예: A동 2층 201호"
            )

        # --- 동 검증 ---
        selected_dong: str | None = None
        if parsed_detail.dong:
            if available_dongs:
                selected_dong = _find_matching_dong(
                    expected_dong=parsed_detail.dong,
                    available_dongs=available_dongs,
                )
                if not selected_dong:
                    raise NestAddressDetailValidationException(
                        "입력한 동 정보가 행정안전부 상세 주소 결과에 존재하지 않습니다."
                    )
            else:
                raise NestAddressDetailValidationException(
                    "이 건물에는 등록된 동 정보가 없습니다."
                )
        elif len(available_dongs) > 1:
            raise NestAddressDetailValidationException(
                "해당 건물에 여러 동이 존재합니다. 상세 주소에 동 정보를 포함해 주세요."
            )
        elif len(available_dongs) == 1:
            selected_dong = available_dongs[0]

        # --- 층/호 검증 ---
        verified_dong = selected_dong
        verified_floor = None
        verified_ho = None

        if parsed_detail.floor or parsed_detail.ho:
            floor_ho_candidates = await self._search_floor_ho_candidates(
                resolved=resolved,
                selected_dong=selected_dong,
            )
            if not floor_ho_candidates:
                raise NestAddressDetailValidationException(
                    "입력한 층/호 정보를 행정안전부에서 확인할 수 없습니다."
                )
            matched_candidates = [
                candidate
                for candidate in floor_ho_candidates
                if _candidate_matches(parsed_detail, candidate)
            ]
            if not matched_candidates:
                raise NestAddressDetailValidationException(
                    "입력한 층/호 정보가 행정안전부 상세 주소 결과에 존재하지 않습니다."
                )

            chosen = matched_candidates[0]
            verified_dong = chosen.dong_name or selected_dong
            verified_floor = chosen.floor_name
            verified_ho = chosen.ho_name

        # --- 정규화된 상세주소 조합 ---
        normalized_detail = _build_detail_text(
            dong=verified_dong,
            floor=verified_floor,
            ho=verified_ho,
        )
        if not normalized_detail:
            normalized_detail = _build_detail_text(
                dong=selected_dong,
                floor=None,
                ho=None,
            )

        return self._build_validated_address(
            resolved=resolved,
            address_detail=normalized_detail or detail_text,
            detail_validated=True,
            dong=verified_dong,
            floor=verified_floor,
            ho=verified_ho,
        )

    async def search_road_address(self, keyword: str) -> ResolvedRoadAddress:
        """
        행정안전부 도로명주소 검색 API를 호출하여 주소를 조회합니다.

        Input:
            keyword (str): 검색할 도로명 주소 키워드

        Output:
            ResolvedRoadAddress: 검색된 도로명 주소 정보

        Exception:
            NestAddressValidationException(400): 검색 결과가 없거나 도로명 주소가 비어 있을 경우
            NestAddressProviderException(500): API 호출 실패 또는 응답 오류 시
        """
        data = await self._request(
            JUSO_SEARCH_URL,
            {
                "confmKey": self.search_api_key,
                "keyword": keyword,
                "resultType": "json",
                "countPerPage": "1",
                "currentPage": "1",
            },
        )

        results = _as_dict(data.get("results"))
        common = _as_dict(results.get("common"))
        self._raise_on_error(common, keyword)

        juso_items = _as_list(results.get("juso"))
        if not juso_items:
            raise NestAddressValidationException(
                "선택한 주소를 행정안전부에서 확인할 수 없습니다."
            )

        first = _as_dict(juso_items[0])
        road_address = first.get("roadAddrPart1") or first.get("roadAddr") or ""
        if not road_address:
            raise NestAddressValidationException(
                "행정안전부 응답에 도로명 주소가 포함되어 있지 않습니다."
            )

        return ResolvedRoadAddress(
            road_address=road_address,
            jibun_address=_clean_text(first.get("jibunAddr")),
            zonecode=_clean_text(first.get("zipNo")),
            adm_cd=_required_field(first, "admCd"),
            rn_mgt_sn=_required_field(first, "rnMgtSn"),
            udrt_yn=_clean_text(first.get("udrtYn")) or "0",
            buld_mnnm=_clean_text(first.get("buldMnnm")) or "0",
            buld_slno=_clean_text(first.get("buldSlno")) or "0",
            bd_mgt_sn=_clean_text(first.get("bdMgtSn")),
            building_name=_clean_text(first.get("bdNm")),
        )

    async def search_detail_addresses(
        self,
        resolved: ResolvedRoadAddress,
        search_type: Literal["dong", "floorho"],
        dong: str | None = None,
    ) -> list[DetailAddressCandidate]:
        """
        행정안전부 상세주소 API를 호출하여 동/층/호 후보 목록을 조회합니다.

        Input:
            resolved (ResolvedRoadAddress): 도로명주소 검색으로 확인된 주소 정보
            search_type (Literal["dong", "floorho"]): 검색 유형 (동 조회 또는 층/호 조회)
            dong (str | None): 층/호 조회 시 필터링할 동 이름

        Output:
            list[DetailAddressCandidate]: 상세 주소 후보 목록

        Exception:
            NestAddressProviderException(500): API 호출 실패 또는 응답 오류 시
        """
        params = {
            "confmKey": self.detail_api_key,
            "admCd": resolved.adm_cd,
            "rnMgtSn": resolved.rn_mgt_sn,
            "udrtYn": resolved.udrt_yn,
            "buldMnnm": resolved.buld_mnnm,
            "buldSlno": resolved.buld_slno,
            "searchType": search_type,
            "resultType": "json",
        }
        if dong:
            params["dong"] = dong

        data = await self._request(JUSO_DETAIL_URL, params)
        results = _as_dict(data.get("results"))
        common = _as_dict(results.get("common"))
        self._raise_on_error(common, search_type)

        detail_items = _as_list(results.get("juso"))
        return [
            DetailAddressCandidate(
                dong_name=_clean_text(item.get("dongNm")),
                floor_name=_clean_text(item.get("floorNm")),
                ho_name=_clean_text(item.get("hoNm")),
            )
            for item in map(_as_dict, detail_items)
        ]

    async def _search_floor_ho_candidates(
        self,
        resolved: ResolvedRoadAddress,
        selected_dong: str | None,
    ) -> list[DetailAddressCandidate]:
        """
        선택된 동을 기준으로 층/호 후보를 조회합니다.

        Input:
            resolved (ResolvedRoadAddress): 도로명주소 검색으로 확인된 주소 정보
            selected_dong (str | None): 선택된 동 이름 (없으면 전체 조회)

        Output:
            list[DetailAddressCandidate]: 층/호 후보 목록

        Exception:
            NestAddressProviderException(500): API 호출 실패 시

        Description:
            동이 지정된 경우 원본 동 이름과 정규화된 동 이름으로 순차 조회합니다.
        """
        if not selected_dong:
            return await self.search_detail_addresses(
                resolved=resolved,
                search_type="floorho",
            )

        dong_candidates = [selected_dong]
        normalized_dong = _normalize_dong_name(selected_dong)
        if normalized_dong and normalized_dong != selected_dong:
            dong_candidates.append(normalized_dong)

        for dong in dong_candidates:
            results = await self.search_detail_addresses(
                resolved=resolved,
                search_type="floorho",
                dong=dong,
            )
            if results:
                return results

        return []

    async def _request(self, url: str, params: dict[str, str]) -> dict[str, Any]:
        """
        행정안전부 API에 GET 요청을 보내고 JSON 응답을 반환합니다.

        Input:
            url (str): 요청 URL
            params (dict[str, str]): 쿼리 파라미터

        Output:
            dict[str, Any]: JSON 응답 데이터

        Exception:
            NestAddressProviderException(500): HTTP 오류 또는 응답 파싱 실패 시
        """
        try:
            response = await self.http_client.get(
                url,
                params=params,
                timeout=JUSO_TIMEOUT,
            )
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise NestAddressProviderException() from exc

    @staticmethod
    def _raise_on_error(common: dict[str, Any], context: str) -> None:
        """
        행정안전부 API 공통 응답의 에러 코드를 확인하고 예외를 발생시킵니다.

        Input:
            common (dict[str, Any]): API 응답의 common 블록
            context (str): 에러 로그에 포함할 요청 컨텍스트 정보

        Exception:
            NestAddressProviderException(500): errorCode가 "0"이 아닌 경우
        """
        error_code = str(common.get("errorCode", "0"))
        if error_code == "0":
            return

        error_message = common.get("errorMessage") or "알 수 없는 오류"
        raise NestAddressProviderException(
            detail=f"행정안전부 API 요청 실패: [{error_code}] {error_message} ({context})"
        )

    @staticmethod
    def _build_validated_address(
        resolved: ResolvedRoadAddress,
        address_detail: str | None,
        detail_validated: bool,
        dong: str | None,
        floor: str | None,
        ho: str | None,
    ) -> ValidatedNestAddress:
        """
        검증 결과를 ValidatedNestAddress 데이터클래스로 조합합니다.

        Input:
            resolved (ResolvedRoadAddress): 도로명주소 검색 결과
            address_detail (str | None): 정규화된 상세 주소
            detail_validated (bool): 상세 주소 검증 성공 여부
            dong (str | None): 검증된 동
            floor (str | None): 검증된 층
            ho (str | None): 검증된 호

        Output:
            ValidatedNestAddress: 검증 완료된 주소 데이터
        """
        full_address = resolved.road_address
        if address_detail:
            full_address = f"{full_address} {address_detail}"

        return ValidatedNestAddress(
            road_address=resolved.road_address,
            jibun_address=resolved.jibun_address,
            zonecode=resolved.zonecode,
            building_name=resolved.building_name,
            address_detail=address_detail,
            full_address=full_address,
            detail_validated=detail_validated,
            dong=dong,
            floor=floor,
            ho=ho,
            adm_cd=resolved.adm_cd,
            rn_mgt_sn=resolved.rn_mgt_sn,
            udrt_yn=resolved.udrt_yn,
            buld_mnnm=resolved.buld_mnnm,
            buld_slno=resolved.buld_slno,
            bd_mgt_sn=resolved.bd_mgt_sn,
        )


def _parse_detail_address(detail_text: str) -> ParsedDetailAddress:
    """
    상세 주소 문자열에서 동/층/호를 정규표현식으로 파싱합니다.

    Input:
        detail_text (str): 사용자 입력 상세 주소

    Output:
        ParsedDetailAddress: 파싱된 동/층/호 정보
    """
    normalized = _clean_text(detail_text) or ""

    dong = None
    floor = None
    ho = None

    dong_match = _DONG_RE.search(normalized)
    if dong_match:
        dong = dong_match.group("dong")

    floor_match = _FLOOR_RE.search(normalized)
    if floor_match:
        floor = floor_match.group("floor")

    ho_match = _HO_RE.search(normalized)
    if ho_match:
        ho = ho_match.group("ho")

    return ParsedDetailAddress(
        original=detail_text,
        normalized=normalized,
        dong=dong,
        floor=floor,
        ho=ho,
    )


def _find_matching_dong(expected_dong: str, available_dongs: list[str]) -> str | None:
    """
    입력된 동 이름과 일치하는 동을 후보 목록에서 찾아 반환합니다.

    Input:
        expected_dong (str): 사용자가 입력한 동 이름
        available_dongs (list[str]): 행정안전부 API에서 조회한 동 후보 목록

    Output:
        str | None: 일치하는 동 이름 (없으면 None)
    """
    normalized_expected = _normalize_dong_name(expected_dong)
    for dong in available_dongs:
        if _normalize_dong_name(dong) == normalized_expected:
            return dong
    return None


def _candidate_matches(
    parsed_detail: ParsedDetailAddress,
    candidate: DetailAddressCandidate,
) -> bool:
    """
    파싱된 상세 주소와 API 후보가 동/층/호 기준으로 일치하는지 확인합니다.

    Input:
        parsed_detail (ParsedDetailAddress): 사용자 입력에서 파싱한 동/층/호
        candidate (DetailAddressCandidate): 행정안전부 API 상세주소 후보

    Output:
        bool: 모든 입력 항목이 후보와 일치하면 True
    """
    if parsed_detail.dong:
        if _normalize_dong_name(candidate.dong_name) != _normalize_dong_name(
            parsed_detail.dong
        ):
            return False

    if parsed_detail.floor:
        if _normalize_floor_name(candidate.floor_name) != _normalize_floor_name(
            parsed_detail.floor
        ):
            return False

    if parsed_detail.ho:
        if _normalize_ho_name(candidate.ho_name) != _normalize_ho_name(
            parsed_detail.ho
        ):
            return False

    return True


def _build_detail_text(
    dong: str | None,
    floor: str | None,
    ho: str | None,
) -> str | None:
    """
    동/층/호를 공백으로 결합하여 상세 주소 문자열을 생성합니다.

    Input:
        dong (str | None): 동 이름
        floor (str | None): 층 이름
        ho (str | None): 호 이름

    Output:
        str | None: 결합된 상세 주소 (모든 값이 None이면 None)
    """
    parts = [part for part in [dong, floor, ho] if part]
    if not parts:
        return None
    return " ".join(parts)


def _clean_text(value: str | None) -> str | None:
    """
    문자열의 연속 공백을 하나로 치환하고 앞뒤 공백을 제거합니다.

    Input:
        value (str | None): 정리할 문자열

    Output:
        str | None: 정리된 문자열 (빈 문자열이면 None)
    """
    if value is None:
        return None
    cleaned = _SPACE_RE.sub(" ", value).strip()
    return cleaned or None


def _same_text(left: str, right: str) -> bool:
    """
    두 문자열이 공백 정규화 후 동일한지 비교합니다.

    Input:
        left (str): 비교할 문자열 1
        right (str): 비교할 문자열 2

    Output:
        bool: 정규화 후 동일하면 True
    """
    return _clean_text(left) == _clean_text(right)


def _normalize_dong_name(value: str | None) -> str | None:
    """
    동 이름에서 '동' 접미사를 제거하고 대문자로 정규화합니다.

    Input:
        value (str | None): 정규화할 동 이름

    Output:
        str | None: 정규화된 동 이름 (빈 값이면 None)
    """
    cleaned = _clean_text(value)
    if not cleaned:
        return None
    return cleaned.removesuffix("동").replace(" ", "").upper()


def _normalize_floor_name(value: str | None) -> str | None:
    """
    층 이름을 정규화합니다. '지하N' → 'BN', 'N층' → 'N' 형태로 변환합니다.

    Input:
        value (str | None): 정규화할 층 이름

    Output:
        str | None: 정규화된 층 이름 (빈 값이면 None)
    """
    cleaned = _clean_text(value)
    if not cleaned:
        return None

    compact = cleaned.replace(" ", "").upper().removesuffix("층")
    basement_match = re.match(r"^지하(?P<digit>\d+)$", compact)
    if basement_match:
        return f"B{basement_match.group('digit')}"

    if re.match(r"^B\d+$", compact):
        return compact

    return compact


def _normalize_ho_name(value: str | None) -> str | None:
    """
    호 이름에서 '호' 접미사를 제거하고 대문자로 정규화합니다.

    Input:
        value (str | None): 정규화할 호 이름

    Output:
        str | None: 정규화된 호 이름 (빈 값이면 None)
    """
    cleaned = _clean_text(value)
    if not cleaned:
        return None
    return cleaned.removesuffix("호").replace(" ", "").upper()


def _as_dict(value: Any) -> dict[str, Any]:
    """값이 dict이면 그대로, 아니면 빈 dict를 반환합니다."""
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    """값을 list로 변환합니다. None이면 빈 리스트, dict이면 단일 항목 리스트를 반환합니다."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return []


def _required_field(item: dict[str, Any], key: str) -> str:
    """
    API 응답에서 필수 필드를 추출합니다.

    Input:
        item (dict[str, Any]): API 응답 항목
        key (str): 필수 필드 키

    Output:
        str: 필드 값

    Exception:
        NestAddressProviderException(500): 필드가 비어 있거나 없을 경우
    """
    value = _clean_text(str(item.get(key) or ""))
    if value:
        return value
    raise NestAddressProviderException(
        detail=f"행정안전부 응답에 필수 필드가 누락되었습니다: {key}"
    )
