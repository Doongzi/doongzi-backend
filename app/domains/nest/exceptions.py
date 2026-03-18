from app.core.exceptions import BadRequestException, InternalServerErrorException


class NestAddressValidationException(BadRequestException):
    """
    주소 검증 시 선택한 주소가 행정안전부 검색 결과와 일치하지 않을 때 발생합니다.
    """

    def __init__(self, detail: str = "주소 검증에 실패했습니다."):
        super().__init__(detail=detail)


class NestAddressDetailValidationException(BadRequestException):
    """
    상세 주소(동/층/호) 검증 시 행정안전부 상세 주소 결과에서 일치하는 항목을 찾을 수 없을 때 발생합니다.
    """

    def __init__(self, detail: str = "상세 주소 검증에 실패했습니다."):
        super().__init__(detail=detail)


class NestAddressProviderException(InternalServerErrorException):
    """
    행정안전부 주소 API 호출 중 네트워크 오류 또는 비정상 응답이 발생했을 때 발생합니다.
    """

    def __init__(self, detail: str = "주소 제공 서비스 요청에 실패했습니다."):
        super().__init__(detail=detail)
