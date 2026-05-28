import uuid

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.exceptions import (
    ConflictException,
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


class ActiveRegistryIssuanceExistsException(ConflictException):
    """같은 둥지에 진행 중인 등기부등본 발급 작업이 있는 경우 발생합니다."""

    def __init__(
        self,
        detail: str = "진행 중인 등기부등본 발급 작업이 있습니다. 잠시 후 다시 시도해 주세요.",
    ):
        super().__init__(detail=detail)


class RegistryReissueNotReadyException(BadRequestException):
    """등기부등본 재발급 진입 조건을 만족하지 못한 경우 발생합니다."""

    def __init__(
        self,
        detail: str = "등기부등본 재발급을 시작할 수 없습니다.",
    ):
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


class LLMReportNotFoundException(NotFoundException):
    """대상 LLM 분석 리포트를 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "LLM 분석 리포트를 찾을 수 없습니다."):
        super().__init__(detail=detail)


class OcrNotReadyException(BadRequestException):
    """OCR 텍스트가 아직 준비되지 않은 경우 발생합니다."""

    def __init__(self, detail: str = "OCR 결과가 아직 준비되지 않았습니다."):
        super().__init__(detail=detail)


class LedgerAnalysisNotReadyException(BadRequestException):
    """건축물대장 분석 입력이 아직 준비되지 않은 경우 발생합니다."""

    def __init__(self, detail: str = "건축물대장 분석을 시작할 수 없습니다."):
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
    """같은 둥지에 대해 LLM 분석을 너무 짧은 간격으로 요청한 경우 발생합니다.

    정상 사용에서는 5분당 3회 한도를 넘길 일이 거의 없고, 메시지로 정확한 임계값을
    노출하면 공격자에게 rate limit 정책을 그대로 알려주는 꼴이라 detail은 일부러 범용
    문구로 둔다. 서버 측 정책(5분 윈도우 3회)은 services/llm_service.py 주석을 참고할 것.
    """

    def __init__(
        self,
        detail: str = "지금은 분석을 시작할 수 없습니다. 잠시 후 다시 시도해 주세요.",
    ):
        super().__init__(detail=detail)


class LLMUserRateLimitException(TooManyRequestsException):
    """유저의 LLM 분석 요청 횟수가 1시간 제한을 초과한 경우 발생합니다."""

    def __init__(
        self, detail: str = "LLM 분석은 1시간에 최대 10회까지 요청할 수 있습니다."
    ):
        super().__init__(detail=detail)


class RiskCooldownException(TooManyRequestsException):
    """같은 둥지에 대해 깡통전세 분석을 너무 짧은 간격으로 요청한 경우 발생합니다.

    LLMCooldownException과 동일한 의도로, 정확한 임계값(30분)을 메시지로 노출하면
    rate limit 정책을 그대로 알려주게 되므로 detail은 범용 문구로 둔다.
    서버 측 정책은 services/can_service.py 의 cooldown 처리부 참고.
    """

    def __init__(
        self,
        detail: str = "지금은 분석을 시작할 수 없습니다. 잠시 후 다시 시도해 주세요.",
    ):
        super().__init__(detail=detail)


class RiskUserRateLimitException(TooManyRequestsException):
    """유저의 깡통전세 분석 요청 횟수가 1시간 제한을 초과한 경우 발생합니다."""

    def __init__(
        self, detail: str = "위험도 분석은 1시간에 최대 10회까지 요청할 수 있습니다."
    ):
        super().__init__(detail=detail)


class InsuranceCooldownException(TooManyRequestsException):
    """같은 둥지에 대해 보증보험 분석을 너무 짧은 간격으로 요청한 경우 발생합니다.

    LLMCooldownException과 동일한 의도로, 정확한 임계값(30분)을 메시지로 노출하지
    않도록 detail은 범용 문구로 둔다.
    서버 측 정책은 services/insurance_service.py 의 cooldown 처리부 참고.
    """

    def __init__(
        self,
        detail: str = "지금은 분석을 시작할 수 없습니다. 잠시 후 다시 시도해 주세요.",
    ):
        super().__init__(detail=detail)


class InsuranceUserRateLimitException(TooManyRequestsException):
    """유저의 보증보험 분석 요청 횟수가 1시간 제한을 초과한 경우 발생합니다."""

    def __init__(
        self, detail: str = "보증보험 분석은 1시간에 최대 10회까지 요청할 수 있습니다."
    ):
        super().__init__(detail=detail)


class ManualUploadDocumentTypeNotSupportedException(BadRequestException):
    """수동 업로드가 지원되지 않는 문서 타입인 경우 발생합니다."""

    def __init__(
        self, detail: str = "수동 업로드는 등기부등본과 건축물대장만 지원합니다."
    ):
        super().__init__(detail=detail)


class ManualUploadPathMismatchException(BadRequestException):
    """전달된 s3_key가 예상 prefix와 일치하지 않는 경우 발생합니다."""

    def __init__(self, detail: str = "업로드 경로가 올바르지 않습니다."):
        super().__init__(detail=detail)


class ManualUploadObjectNotFoundException(BadRequestException):
    """complete 단계에서 대상 S3 오브젝트를 찾을 수 없는 경우 발생합니다.

    FE가 presigned URL로의 PUT 업로드를 건너뛰거나 실패한 뒤 complete를 호출하면
    서버에서 파일을 찾지 못한다. AWS 장애(500)와 구분해 클라이언트 오류로 돌려준다.
    """

    def __init__(
        self,
        detail: str = "업로드된 파일을 찾을 수 없어요. 먼저 파일을 업로드해 주세요.",
    ):
        super().__init__(detail=detail)


class ManualUploadFileTooLargeException(BadRequestException):
    """업로드된 파일이 허용 크기를 초과한 경우 발생합니다."""

    def __init__(self, detail: str = "파일 크기는 10MB 이하여야 합니다."):
        super().__init__(detail=detail)


class ManualUploadInvalidContentTypeException(BadRequestException):
    """업로드된 파일의 Content-Type이 application/pdf가 아닌 경우 발생합니다."""

    def __init__(self, detail: str = "PDF 파일만 업로드할 수 있습니다."):
        super().__init__(detail=detail)


class ManualUploadInvalidPdfException(BadRequestException):
    """업로드된 파일이 유효한 PDF가 아닌 경우 발생합니다(매직바이트 검증 실패)."""

    def __init__(self, detail: str = "유효한 PDF 파일이 아닙니다."):
        super().__init__(detail=detail)
