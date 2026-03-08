from app.core.exceptions import NotFoundException, ForbiddenException


class NestNotFoundException(NotFoundException):
    """
    둥지(Nest)를 찾을 수 없을 때 발생하는 예외입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "둥지를 찾을 수 없습니다.")

    Output:
        None

    Exception:
        None

    Description:
        - 존재하지 않는 nest_id로 조회 시 사용합니다.
    """

    def __init__(self, detail: str = "둥지를 찾을 수 없습니다."):
        super().__init__(detail=detail)


class NestPermissionException(ForbiddenException):
    """
    둥지(Nest)에 대한 권한이 없을 때 발생하는 예외입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "해당 둥지에 대한 권한이 없습니다.")

    Output:
        None

    Exception:
        None

    Description:
        - 다른 사용자의 둥지에 접근하려 할 때 사용합니다.
    """

    def __init__(self, detail: str = "해당 둥지에 대한 권한이 없습니다."):
        super().__init__(detail=detail)


class IssuanceTaskNotFoundException(NotFoundException):
    """
    발급 태스크를 찾을 수 없을 때 발생하는 예외입니다.

    Input:
        detail (str): 에러 상세 메시지 (기본값: "발급 태스크를 찾을 수 없습니다.")

    Output:
        None

    Exception:
        None

    Description:
        - 존재하지 않는 task_id로 조회 시 사용합니다.
    """

    def __init__(self, detail: str = "발급 태스크를 찾을 수 없습니다."):
        super().__init__(detail=detail)
