from fastapi import Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.core.exceptions import (
    MissingTokenException,
    InvalidTokenException,
    WrongTokenTypeException,
)
from app.core.security import verify_token

_bearer = HTTPBearer(auto_error=False)


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """
    Input:
        credentials (HTTPAuthorizationCredentials | None): Authorization 헤더의 Bearer 토큰 (없으면 None)

    Output:
        str: 토큰 페이로드의 sub 값 (user_id)

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): 액세스 토큰이 아닌 리프레시 토큰을 전달한 경우
        InvalidTokenException(401): sub 클레임이 없는 경우

    Description:
        Authorization: Bearer {token} 헤더에서 JWT 액세스 토큰을 추출하고 검증하여
        user_id(sub 클레임)를 반환합니다.
        리프레시 토큰을 액세스 토큰 자리에 사용하는 것을 차단합니다.
        헤더가 없는 경우 FastAPI 기본 403 대신 커스텀 401을 반환합니다.
    """
    if credentials is None:
        raise MissingTokenException()
    token = credentials.credentials
    payload = verify_token(token)

    if payload.get("type") == "refresh":
        raise WrongTokenTypeException()

    user_id: str | None = payload.get("sub")
    if not user_id:
        raise InvalidTokenException()

    return user_id
