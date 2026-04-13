import uuid

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.exceptions import (
    InternalServerErrorException,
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


class PriceNotFoundException(NotFoundException):
    """시세를 조회할 수 없는 경우 발생합니다."""

    def __init__(self, nest_id: uuid.UUID, detail: str = "시세를 조회할 수 없습니다."):
        self.nest_id = nest_id
        super().__init__(detail=detail)


class MissingExclusiveAreaException(BadRequestException):
    """전용면적이 누락된 경우 발생합니다."""

    def __init__(
        self,
        nest_id: uuid.UUID,
        detail: str = "전용면적 정보가 필요합니다. 둥지 정보를 수정해주세요.",
    ):
        self.nest_id = nest_id
        super().__init__(detail=detail)


class OcrDataNotFoundException(NotFoundException):
    """등기부등본 OCR 데이터를 찾을 수 없는 경우 발생합니다."""

    def __init__(
        self,
        nest_id: uuid.UUID,
        detail: str = "등기부등본 OCR 데이터가 없습니다. 발급 후 다시 시도해주세요.",
    ):
        self.nest_id = nest_id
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


class LLMCooldownException(TooManyRequestsException):
    """같은 둥지에 대해 LLM 분석을 너무 짧은 간격으로 요청한 경우 발생합니다."""

    def __init__(
        self,
        detail: str = "LLM 분석은 5분에 1회만 요청할 수 있습니다. 잠시 후 다시 시도해주세요.",
    ):
        super().__init__(detail=detail)


class LLMUserRateLimitException(TooManyRequestsException):
    """유저의 LLM 분석 요청 횟수가 1시간 제한을 초과한 경우 발생합니다."""

    def __init__(
        self, detail: str = "LLM 분석은 1시간에 최대 10회까지 요청할 수 있습니다."
    ):
        super().__init__(detail=detail)


class RiskCooldownException(TooManyRequestsException):
    """같은 둥지에 대해 깡통전세 분석을 너무 짧은 간격으로 요청한 경우 발생합니다."""

    def __init__(
        self,
        detail: str = "깡통전세 분석은 30분에 1회만 요청할 수 있습니다. 잠시 후 다시 시도해주세요.",
    ):
        super().__init__(detail=detail)


class RiskUserRateLimitException(TooManyRequestsException):
    """유저의 깡통전세 분석 요청 횟수가 1시간 제한을 초과한 경우 발생합니다."""

    def __init__(
        self, detail: str = "깡통전세 분석은 1시간에 최대 10회까지 요청할 수 있습니다."
    ):
        super().__init__(detail=detail)


class InsuranceCooldownException(TooManyRequestsException):
    """같은 둥지에 대해 보증보험 분석을 너무 짧은 간격으로 요청한 경우 발생합니다."""

    def __init__(
        self,
        detail: str = "보증보험 분석은 30분에 1회만 요청할 수 있습니다. 잠시 후 다시 시도해주세요.",
    ):
        super().__init__(detail=detail)


class InsuranceUserRateLimitException(TooManyRequestsException):
    """유저의 보증보험 분석 요청 횟수가 1시간 제한을 초과한 경우 발생합니다."""

    def __init__(
        self, detail: str = "보증보험 분석은 1시간에 최대 10회까지 요청할 수 있습니다."
    ):
        super().__init__(detail=detail)
