from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    NotFoundException,
    UnauthorizedException,
)


# 400
class AlreadyWithdrawnException(BadRequestException):
    """
    이미 탈퇴 처리된 계정으로 요청이 들어온 경우 발생합니다.
    탈퇴 API 재호출 및 탈퇴 계정의 로그인 시도 시 사용됩니다.
    """

    def __init__(self, detail: str = "이미 탈퇴한 계정입니다."):
        super().__init__(detail=detail)


class SocialUserPasswordChangeException(BadRequestException):
    """
    소셜 로그인 유저가 비밀번호 변경을 시도할 때 발생합니다.
    """

    def __init__(self, detail: str = "소셜 로그인 유저는 비밀번호 변경이 불가합니다."):
        super().__init__(detail=detail)


class InvalidImageTypeException(BadRequestException):
    """
    프로필 이미지 업로드 시 허용되지 않는 content_type인 경우 발생합니다.
    """

    def __init__(self, detail: str = "지원하지 않는 이미지 형식입니다."):
        super().__init__(detail=detail)


# 401
class InvalidCurrentPasswordException(UnauthorizedException):
    """
    비밀번호 변경 시 현재 비밀번호가 일치하지 않는 경우 발생합니다.
    """

    def __init__(self, detail: str = "현재 비밀번호가 일치하지 않습니다."):
        super().__init__(detail=detail)


# 404
class UserNotFoundException(NotFoundException):
    """
    토큰은 유효하나 DB에 유저가 존재하지 않는 경우 발생합니다.
    """

    def __init__(self, detail: str = "유저 정보를 찾을 수 없습니다."):
        super().__init__(detail=detail)


# 409
class UnpaidSubscriptionException(ConflictException):
    """
    미결제 구독이 존재하여 탈퇴가 불가한 경우 발생합니다.
    Payment 모델 도입 후 활성화됩니다.
    """

    def __init__(self, detail: str = "미결제 구독이 존재하여 탈퇴할 수 없습니다."):
        super().__init__(detail=detail)


class NicknameDuplicateException(ConflictException):
    """
    이미 사용 중인 닉네임으로 변경을 시도할 때 발생합니다.
    """

    def __init__(self, detail: str = "이미 사용 중인 닉네임입니다."):
        super().__init__(detail=detail)
