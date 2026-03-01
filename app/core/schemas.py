from typing import Generic, TypeVar
from pydantic import BaseModel, Field
from fastapi import status

T = TypeVar("T")


class BaseResponse(BaseModel, Generic[T]):
    """
    모든 API의 성공 응답에 공통으로 적용되는 제네릭 래퍼 클래스입니다.
    """

    status: int = Field(default=status.HTTP_200_OK, description="HTTP 상태 코드")
    message: str = Field(default="OK", description="응답 메시지")
    data: T | None = Field(default=None, description="실제 응답 데이터")
