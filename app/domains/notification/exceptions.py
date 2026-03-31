from app.core.exceptions import ForbiddenException, NotFoundException


# ==== 403 Forbidden ====
class NotificationPermissionException(ForbiddenException):
    """다른 사용자의 알림에 접근하려는 경우 발생합니다."""

    def __init__(self, detail: str = "해당 알림에 대한 권한이 없습니다."):
        super().__init__(detail=detail)


# ==== 404 Not Found ====
class NotificationNotFoundException(NotFoundException):
    """대상 알림을 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "알림을 찾을 수 없습니다."):
        super().__init__(detail=detail)
