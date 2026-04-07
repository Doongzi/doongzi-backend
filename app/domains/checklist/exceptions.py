from app.core.exceptions import (
    BadRequestException,
    InternalServerErrorException,
    NotFoundException,
    TooManyRequestsException,
)


class ChecklistStatusNotFoundException(NotFoundException):
    """해당 둥지에서 체크리스트 항목을 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "체크리스트 항목을 찾을 수 없습니다."):
        super().__init__(detail=detail)


class IssuanceTaskNotFoundException(NotFoundException):
    """대상 발급 작업을 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "발급 작업을 찾을 수 없습니다."):
        super().__init__(detail=detail)


class OcrTaskNotFoundException(NotFoundException):
    """대상 OCR 작업을 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "OCR 작업을 찾을 수 없습니다."):
        super().__init__(detail=detail)


class FileNotFoundException(NotFoundException):
    """대상 파일을 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "파일을 찾을 수 없습니다."):
        super().__init__(detail=detail)


class OcrNotReadyException(BadRequestException):
    """OCR 텍스트가 아직 준비되지 않은 경우 발생합니다."""

    def __init__(self, detail: str = "OCR 결과가 아직 준비되지 않았습니다."):
        super().__init__(detail=detail)


class LLMAPIException(InternalServerErrorException):
    """LLM API 호출에 실패한 경우 발생합니다."""

    def __init__(self, detail: str = "LLM API 호출에 실패했습니다."):
        super().__init__(detail=detail)


class LLMRateLimitException(TooManyRequestsException):
    """LLM API 요청 한도를 초과한 경우 발생합니다."""

    def __init__(
        self,
        detail: str = "LLM API 요청 한도를 초과했습니다. 잠시 후 다시 시도해주세요.",
    ):
        super().__init__(detail=detail)


class LLMResponseParseException(InternalServerErrorException):
    """LLM 응답을 파싱할 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "LLM 응답을 파싱할 수 없습니다."):
        super().__init__(detail=detail)
