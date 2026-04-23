from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppBaseException(Exception):
    """
    프로젝트의 최상위 커스텀 예외 클래스입니다.

    Input:
        status_code (int): 클라이언트에게 반환할 HTTP 상태 코드
        detail (str): 에러 상세 메시지

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - 모든 도메인별 커스텀 예외는 반드시 이 클래스를 상속받아 구현해야 합니다.
        - main.py의 전역 핸들러에서 이 클래스를 캐치하여 일관된 응답을 생성합니다.
    """

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail


class BadRequestException(AppBaseException):
    """
    400 Bad Request 상황을 위한 예외 클래스입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "잘못된 요청입니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - 입력값이 유효하지 않거나 논리적으로 잘못된 요청일 때 사용합니다.
    """

    def __init__(self, detail: str = "잘못된 요청입니다."):
        super().__init__(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


class UnauthorizedException(AppBaseException):
    """
    401 Unauthorized 상황을 위한 예외 클래스입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "인증 자격 증명에 실패했습니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - JWT 토큰이 없거나, 만료되었거나, 잘못된 경우 등 인증 오류에 사용합니다.
    """

    def __init__(self, detail: str = "인증 자격 증명에 실패했습니다."):
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


class MissingTokenException(UnauthorizedException):
    """
    Authorization 헤더가 없는 경우 발생합니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "인증이 필요합니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - Authorization: Bearer 헤더가 아예 없는 요청에 사용합니다.
    """

    def __init__(self, detail: str = "인증이 필요합니다."):
        super().__init__(detail=detail)


class TokenExpiredException(UnauthorizedException):
    """
    JWT 토큰이 만료된 경우 발생합니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "토큰이 만료되었습니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - jwt.ExpiredSignatureError 발생 시 사용합니다.
    """

    def __init__(self, detail: str = "토큰이 만료되었습니다."):
        super().__init__(detail=detail)


class InvalidTokenException(UnauthorizedException):
    """
    JWT 토큰이 위변조되었거나 화이트리스트에 없는 경우 발생합니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "유효하지 않은 토큰입니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - jwt.PyJWTError 발생 시 또는 Redis 화이트리스트 불일치 시 사용합니다.
    """

    def __init__(self, detail: str = "유효하지 않은 토큰입니다."):
        super().__init__(detail=detail)


class WrongTokenTypeException(UnauthorizedException):
    """
    액세스 토큰이 필요한 자리에 리프레시 토큰을 전달한 경우 발생합니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "액세스 토큰이 필요합니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - type 클레임이 "refresh"인 토큰을 액세스 토큰 자리에 사용한 경우에 사용합니다.
    """

    def __init__(self, detail: str = "액세스 토큰이 필요합니다."):
        super().__init__(detail=detail)


class NotFoundException(AppBaseException):
    """
    404 Not Found 상황을 위한 예외 클래스입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "요청한 리소스를 찾을 수 없습니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - DB에서 특정 식별자(ID)로 데이터를 조회했을 때 결과가 없는 경우 사용합니다.
    """

    def __init__(self, detail: str = "요청한 리소스를 찾을 수 없습니다."):
        super().__init__(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


class ForbiddenException(AppBaseException):
    """
    403 Forbidden 상황을 위한 예외 클래스입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "접근 권한이 없습니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - 인증은 됐지만, 요청한 리소스에 대한 권한이 없는 경우 사용합니다.
    """

    def __init__(self, detail: str = "접근 권한이 없습니다."):
        super().__init__(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


class ConflictException(AppBaseException):
    """
    409 Conflict 상황을 위한 예외 클래스입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "요청이 현재 서버 상태와 충돌합니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - 현재 리소스 상태와 충돌하는 요청일 때 사용합니다.
    """

    def __init__(self, detail: str = "요청이 현재 서버 상태와 충돌합니다."):
        super().__init__(status_code=status.HTTP_409_CONFLICT, detail=detail)


class TooManyRequestsException(AppBaseException):
    """
    429 Too Many Requests 상황을 위한 예외 클래스입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "너무 많은 요청이 발생했습니다.")

    Output:
        None

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - API Rate Limiting에 걸린 경우 사용합니다.
    """

    def __init__(
        self, detail: str = "너무 많은 요청이 발생했습니다. 잠시 후 다시 시도해주세요."
    ):
        super().__init__(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=detail)


class InternalServerErrorException(AppBaseException):
    """
    500 Internal Server Error 상황을 위한 예외 클래스입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "서버 내부 오류입니다.")

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - 서버 내부에서 예기치 못한 오류가 발생한 경우 사용합니다.
    """

    def __init__(self, detail: str = "서버 내부 오류입니다."):
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=detail
        )


async def app_base_exception_handler(
    request: Request, exc: AppBaseException
) -> JSONResponse:
    """
    Input:
        request (Request): HTTP 요청 객체
        exc (AppBaseException): 커스텀 비즈니스 예외 객체
    Output:
        JSONResponse: 상태 코드와 통일된 에러 응답 구조
    Exception:
        없음
    Description:
        - AppBaseException을 상속받은 모든 비즈니스 예외를 잡아 공통 JSON 포맷으로 반환합니다.
    """
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "status": exc.status_code,
            "message": exc.detail,
            "data": None,
        },
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    Input:
        request (Request): 클라이언트의 HTTP API 요청 객체
        exc (RequestValidationError): Pydantic 스키마 검증 실패 시 발생하는 예외 객체

    Output:
        JSONResponse: HTTP 422 상태 코드와 정제된 에러 배열이 포함된 표준 에러 응답

    Exception:
        없음

    Description:
        - Pydantic의 기본 422 에러 메시지를 파싱하여 프론트엔드가 폼(Form) 필드별 에러 처리를
          쉽게 할 수 있도록 [{"field": "필드명", "reason": "사유"}] 형태로 정제하여 반환합니다.
    """
    error_details = []

    for error in exc.errors():
        # loc 튜플의 마지막 요소를 필드명으로 사용 (예: ('body', 'email') -> 'email')
        field = error.get("loc")[-1] if error.get("loc") else "unknown"
        reason = error.get("msg", "잘못된 입력값입니다.")

        error_details.append({"field": str(field), "reason": reason})

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "status": status.HTTP_422_UNPROCESSABLE_CONTENT,
            "message": "입력값이 올바르지 않습니다.",
            "data": error_details,
        },
    )
