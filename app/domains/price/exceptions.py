"""Price 모듈 예외 클래스.

시세 조회 과정에서 발생하는 도메인 특화 예외를 정의한다.
HTTP 상태 코드와 무관하게, 내부 로직 흐름 제어를 위한 예외이다.

사용 예시:
    try:
        resolved = await juso_client.resolve(address)
    except AddressResolutionError as e:
        # fallback: 다른 방식으로 재시도
        logger.warning("주소 해석 실패, fallback 시도: %s", e.reason)
"""

from __future__ import annotations


class PriceClientError(Exception):
    """Price 모듈의 기본 예외 클래스.

    모든 price 관련 예외는 이 클래스를 상속한다.
    Service 레이어에서 이 예외를 캐치하여 fallback 로직을 결정한다.
    """

    pass


class AddressResolutionError(PriceClientError):
    """주소 해석 실패 예외.

    JusoClient에서 주소를 정규화하거나 코드를 조회하는 데 실패했을 때 발생한다.

    Attributes:
        address: 해석에 실패한 원본 주소 문자열
        reason: 실패 사유 (예: "검색 결과 없음", "API 호출 실패")
    """

    def __init__(self, address: str, reason: str) -> None:
        self.address = address
        self.reason = reason
        super().__init__(f"주소 해석 실패: {address} - {reason}")


class DataParsingError(PriceClientError):
    """데이터 파싱 실패 예외.

    외부 API 응답을 파싱하는 과정에서 예상치 못한 형식을 만났을 때 발생한다.

    Attributes:
        source: 데이터 소스 이름 (예: "rtech", "hometax")
        reason: 파싱 실패 사유
    """

    def __init__(self, source: str, reason: str) -> None:
        self.source = source
        self.reason = reason
        super().__init__(f"[{source}] 데이터 파싱 실패: {reason}")


class SourceUnavailableError(PriceClientError):
    """시세 소스 불가용 예외.

    외부 시세 API가 일시적으로 응답하지 않거나, health check에 실패했을 때 발생한다.

    Attributes:
        source: 불가용 상태인 소스 이름
        reason: 불가용 사유 (예: "타임아웃", "HTTP 503")
    """

    def __init__(self, source: str, reason: str) -> None:
        self.source = source
        self.reason = reason
        super().__init__(f"[{source}] 소스 불가용: {reason}")


class InsufficientAddressError(PriceClientError):
    """주소 정보 부족 예외.

    시세 조회에 필요한 주소 필드(예: 법정동코드, PNU 코드)가 누락되었을 때 발생한다.

    Attributes:
        missing_fields: 누락된 필드 목록
    """

    def __init__(self, missing_fields: list[str]) -> None:
        self.missing_fields = missing_fields
        fields_str = ", ".join(missing_fields)
        super().__init__(f"시세 조회에 필요한 주소 정보 부족: {fields_str}")
