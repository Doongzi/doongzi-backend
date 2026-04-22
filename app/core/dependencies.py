import uuid
from typing import AsyncIterator

import httpx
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


def get_current_user_uuid(
    user_id: str = Depends(get_current_user_id),
) -> uuid.UUID:
    """
    Input:
        user_id (str): JWT access token의 sub 클레임에서 추출한 사용자 ID 문자열

    Output:
        uuid.UUID: UUID 객체로 변환된 사용자 ID

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): sub가 없거나 UUID 형식이 아닌 경우

    Description:
        - get_current_user_id()로 검증된 sub 값을 받아 UUID 객체로 변환합니다.
        - 도메인 서비스에서 user_id를 UUID로 비교할 때 타입 불일치를 방지합니다.
    """
    try:
        return uuid.UUID(user_id)
    except ValueError as exc:
        raise InvalidTokenException() from exc


# httpx 기본값(timeout=5s)이지만 명시적 Timeout 으로 connect/read/write/pool 을 분리.
# 외부 API(Juso, MOLIT, RTMS 등) 가 read 단계에서 멈춰 워커가 무기한 점유되는 사고 방지.
_HTTP_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
_HTTP_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20)


async def get_http_client() -> AsyncIterator[httpx.AsyncClient]:
    """
    Input:
        없음

    Output:
        httpx.AsyncClient: 비동기 HTTP 클라이언트 인스턴스

    Exception:
        없음

    Description:
        - 요청 단위로 httpx.AsyncClient를 생성하여 제공합니다.
        - 요청이 끝나면 클라이언트를 정리합니다.
        - 외부 API 호출이 필요한 서비스에 주입됩니다.
        - timeout/limits 명시: read 무한대기/커넥션 누수로 인한 워커 점유 방지.
    """
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT, limits=_HTTP_LIMITS) as client:
        yield client
