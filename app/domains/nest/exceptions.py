from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)


# ==== 400 Bad Request ====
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


class NestInvalidStateException(BadRequestException):
    """
    둥지 수정 후 최종 상태가 유효하지 않을 때 발생합니다.
    (contract_type, deposit, rent 필수값 누락 또는 음수)
    """

    def __init__(self, detail: str = "둥지 상태가 유효하지 않습니다."):
        super().__init__(detail=detail)


# ==== 403 Forbidden ====
class NestPermissionException(ForbiddenException):
    """대상 둥지에 대한 권한이 없는 경우 발생합니다."""

    def __init__(self, detail: str = "해당 둥지에 대한 권한이 없습니다."):
        super().__init__(detail=detail)


# ==== 404 Not Found ====
class NestNotFoundException(NotFoundException):
    """대상 둥지를 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "둥지를 찾을 수 없습니다."):
        super().__init__(detail=detail)


class NestTypeItemNotFoundException(NotFoundException):
    """
    주택 유형에 매핑된 체크리스트 항목이 존재하지 않을 때 발생합니다.
    """

    def __init__(self):
        super().__init__("해당 주택 유형에 매핑된 체크리스트 항목이 없습니다.")


class PropertyTypeNotFoundException(NotFoundException):
    """유효하지 않은 주택 유형 코드인 경우 발생합니다."""

    def __init__(self, detail: str = "존재하지 않는 주택 유형입니다."):
        super().__init__(detail=detail)


# ==== 409 Conflict ====
class NestDuplicateAddressException(ConflictException):
    """동일 사용자가 이미 같은 도로명 주소 + 상세 주소로 활성 둥지를 보유한 경우 발생합니다."""

    def __init__(self, detail: str = "이미 동일한 주소의 둥지가 존재합니다."):
        super().__init__(detail=detail)


class NestChecklistAlreadyInitializedException(ConflictException):
    """
    체크리스트 초기화 시 해당 둥지에 이미 초기화된 체크리스트가 존재할 때 발생합니다.
    """

    def __init__(self):
        super().__init__("해당 둥지의 체크리스트가 이미 초기화되어 있습니다.")
