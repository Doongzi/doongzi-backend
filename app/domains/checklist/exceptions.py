import uuid

from app.core.exceptions import BadRequestException, NotFoundException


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

    def __init__(
        self, nest_id: uuid.UUID, detail: str = "시세를 조회할 수 없습니다."
    ):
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
