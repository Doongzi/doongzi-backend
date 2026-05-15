from app.core.exceptions import (
    BadRequestException,
    TooManyRequestsException,
    NotFoundException,
    UnauthorizedException,
)


# ==== 400 Bad Request ====
class EmailAlreadyExistsException(BadRequestException):
    """
    회원가입 시 이미 존재하는 이메일일 경우 발생합니다.
    """

    def __init__(self, detail: str = "이미 가입된 계정입니다."):
        super().__init__(detail=detail)


class SocialUserPasswordResetException(BadRequestException):
    """
    소셜 로그인 사용자가 비밀번호 재설정을 시도할 경우 발생합니다.
    """

    def __init__(
        self,
        detail: str = "소셜 로그인으로 가입된 계정입니다. 해당 소셜 서비스를 이용해주세요.",
    ):
        super().__init__(detail=detail)


class InvalidVerificationCodeException(BadRequestException):
    """
    인증 코드가 일치하지 않는 경우 발생합니다.
    """

    def __init__(self, detail: str = "인증 코드가 일치하지 않습니다."):
        super().__init__(detail=detail)


class UnderAgeSignupException(BadRequestException):
    """
    만 14세 미만 사용자가 회원가입을 시도하는 경우 발생합니다.
    """

    def __init__(self, detail: str = "만 14세 미만은 가입할 수 없습니다."):
        super().__init__(detail=detail)


class NicknameAlreadyExistsException(BadRequestException):
    """
    회원가입 시 이미 존재하는 닉네임일 경우 발생합니다.
    """

    def __init__(self, detail: str = "이미 사용 중인 닉네임입니다."):
        super().__init__(detail=detail)


class SocialLoginAttemptException(BadRequestException):
    """
    소셜 로그인으로 가입된 계정으로 로컬 로그인을 시도할 경우 발생합니다.
    """

    def __init__(
        self, detail: str = "소셜 로그인으로 가입된 계정입니다. 다시 시도해주세요."
    ):
        super().__init__(detail=detail)


class OAuthPermissionDeniedException(BadRequestException):
    """
    소셜 로그인 시 필수 정보(이메일 등) 제공에 동의하지 않은 경우 발생합니다.
    """

    def __init__(
        self,
        detail: str = "이메일 정보 및 필수 권한 제공에 동의하셔야 서비스 이용이 가능합니다.",
    ):
        super().__init__(detail=detail)


class LocalAccountAlreadyExistsException(BadRequestException):
    """
    소셜 로그인 시도 시 동일한 이메일의 로컬 계정이 이미 존재하는 경우 발생합니다.
    """

    def __init__(
        self,
        detail: str = "해당 이메일은 이미 일반 계정으로 가입되어 있습니다. 일반 계정으로 로그인해주세요.",
    ):
        super().__init__(detail=detail)


# ==== 401 Unauthorized ====
class InvalidCredentialsException(UnauthorizedException):
    """
    로그인 시 이메일 또는 비밀번호가 틀린 경우 발생합니다.
    """

    def __init__(
        self, detail: str = "아이디 또는 비밀번호가 틀렸습니다. 다시 시도해주세요."
    ):
        super().__init__(detail=detail)


class EmailNotVerifiedException(UnauthorizedException):
    """
    이메일 인증이 완료되지 않은 경우 발생합니다.
    """

    def __init__(self, detail: str = "이메일 인증이 완료되지 않았습니다."):
        super().__init__(detail=detail)


class InvalidPasswordResetTokenException(UnauthorizedException):
    """
    비밀번호 재설정 토큰이 저장된 값과 일치하지 않는 경우 발생합니다.
    """

    def __init__(self, detail: str = "비밀번호 재설정 토큰이 일치하지 않습니다."):
        super().__init__(detail=detail)


class InvalidRefreshTokenException(UnauthorizedException):
    """
    리프레시 토큰이 만료되었거나 유효하지 않은 경우 발생합니다.
    """

    def __init__(
        self,
        detail: str = "JWT 리프레시 토큰이 만료되었거나 유효하지 않습니다. 다시 로그인해주세요.",
    ):
        super().__init__(detail=detail)


class OAuthSessionExpiredException(UnauthorizedException):
    """
    프론트엔드에서 전달받은 소셜 로그인 ID 토큰이 만료되었거나 유효하지 않은 경우 발생합니다.
    """

    def __init__(
        self, detail: str = "인증 세션이 만료되었습니다. 다시 로그인해주세요."
    ):
        super().__init__(detail=detail)


# ==== 404 Not Found ====
class UserNotFoundByEmailException(NotFoundException):
    """
    비밀번호 재설정 시 가입되지 않은 이메일일 경우 발생합니다.
    """

    def __init__(self, detail: str = "가입되지 않은 이메일입니다."):
        super().__init__(detail=detail)


class VerificationCodeNotFoundException(NotFoundException):
    """
    인증 코드가 존재하지 않거나 만료된 경우 발생합니다.
    """

    def __init__(self, detail: str = "인증 코드가 만료되었거나 존재하지 않습니다."):
        super().__init__(detail=detail)


class PasswordResetTokenNotFoundException(NotFoundException):
    """
    비밀번호 재설정 토큰이 존재하지 않거나 만료된 경우 발생합니다.
    """

    def __init__(
        self, detail: str = "비밀번호 재설정 토큰이 만료되었거나 존재하지 않습니다."
    ):
        super().__init__(detail=detail)


# ==== 429 Too Many Requests ====
class EmailRateLimitException(TooManyRequestsException):
    """
    이메일 발송 제한(Rate Limit) 초과 시 발생합니다.
    """

    def __init__(self, detail: str = "이메일 발송은 1분에 1회만 가능합니다."):
        super().__init__(detail=detail)


class LoginRateLimitException(TooManyRequestsException):
    """
    로그인 시도 제한(Rate Limit) 초과 시 발생합니다.
    """

    def __init__(
        self, detail: str = "로그인 시도가 너무 많습니다. 잠시 후 다시 시도해주세요."
    ):
        super().__init__(detail=detail)


class VerificationRateLimitException(TooManyRequestsException):
    """
    인증/검증 시도 제한(Rate Limit) 초과 시 발생합니다.
    """

    def __init__(
        self,
        detail: str = "인증 시도가 너무 많습니다. 잠시 후 다시 시도해주세요.",
    ):
        super().__init__(detail=detail)
