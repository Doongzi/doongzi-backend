from app.core.exceptions import NotFoundException
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException  # noqa: F401


class IssuanceTaskNotFoundException(NotFoundException):
    """대상 발급 작업을 찾을 수 없는 경우 발생합니다."""

    def __init__(self, detail: str = "발급 작업을 찾을 수 없습니다."):
        super().__init__(detail=detail)
