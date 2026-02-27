from fastapi import status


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


class CredentialsException(AppBaseException):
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
