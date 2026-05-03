from app.core.exceptions import (
    BadRequestException,
    NotFoundException,
    TooManyRequestsException,
)


class ClauseInvalidInputException(BadRequestException):
    """특약 분석 입력값이 정책 한도를 벗어난 경우 발생합니다."""

    def __init__(self, detail: str = "특약 입력값이 올바르지 않습니다."):
        super().__init__(detail)


class ClauseTaskNotFoundException(NotFoundException):
    def __init__(self):
        super().__init__("독소조항 분석 작업을 찾을 수 없습니다.")


class ClauseUserRateLimitException(TooManyRequestsException):
    """유저의 독소조항 분석 요청 횟수가 1시간 제한을 초과한 경우 발생합니다."""

    def __init__(self):
        super().__init__("독소조항 분석은 1시간에 최대 10회까지 요청할 수 있습니다.")
