from app.core.exceptions import NotFoundException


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
