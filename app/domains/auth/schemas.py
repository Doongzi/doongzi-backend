from pydantic import BaseModel, EmailStr, Field
from app.models.enums import EmailPurposeEnum as EmailPurpose


# 이메일 전송
class EmailSendRequest(BaseModel):
    email: EmailStr = Field(..., description="인증 코드를 받을 이메일 주소")
    purpose: EmailPurpose = Field(
        ..., description="이메일 발송 목적 (회원가입 또는 비밀번호 재설정)"
    )


class EmailSendData(BaseModel):
    expires_in_sec: int = Field(..., description="인증 코드 만료 시간 (초 단위)")


# 인증 코드 검증
class EmailVerifyRequest(BaseModel):
    email: EmailStr = Field(..., description="인증을 요청한 이메일 주소")
    code: str = Field(
        ...,
        max_length=6,
        min_length=6,
        pattern=r"^\d{6}$",
        description="6자리 숫자로 구성된 인증 코드",
    )


class EmailVerifyData(BaseModel):
    verified: bool = Field(..., description="인증 성공 여부")
