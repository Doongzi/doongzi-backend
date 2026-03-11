from app.core.exceptions import ForbiddenException, NotFoundException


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


class IssuanceTaskNotFoundException(NotFoundException):
    """대상 발급 작업을 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "발급 작업을 찾을 수 없습니다."):
        super().__init__(detail=detail)
