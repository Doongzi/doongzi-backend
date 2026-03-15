from datetime import date
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator
from app.models.enums import EmailPurposeEnum as EmailPurpose
from app.core.config import get_settings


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


# 랜덤 닉네임 생성
class RandomNicknameData(BaseModel):
    nickname: str = Field(..., description="자동 생성된 고유한 닉네임")


# 회원가입
class SignUpRequest(BaseModel):
    email: EmailStr = Field(..., description="인증이 완료된 이메일")
    password: str = Field(
        ...,
        min_length=10,
        description="영문(ASCII)/숫자/특수문자 혼합 10자 이상, 공백 불가",
    )
    nickname: str = Field(..., min_length=2, max_length=20, description="사용자 닉네임")
    birth: date = Field(..., description="YYYY-MM-DD 형식의 생년월일")

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        """
        Input:
            v (str): 사용자가 입력한 비밀번호

        Output:
            str: 유효성 검증을 통과한 비밀번호

        Exception:
            ValueError: 영문(ASCII), 숫자, 특수문자 중 하나라도 없거나 공백이 포함된 경우 발생

        Description:
            - Pydantic v2의 pydantic-core는 Rust regex 크레이트를 사용하여 lookahead를 지원하지 않으므로
              field_validator로 조건을 직접 검증합니다.
            - 한글 등 비ASCII 문자는 영문으로 인정하지 않습니다.
            - 공백은 특수문자로 인정하지 않으며, 비밀번호 내 포함 자체를 금지합니다.
        """
        has_letter = any(c.isascii() and c.isalpha() for c in v)
        has_digit = any(c.isdigit() for c in v)
        has_special = any(not c.isalnum() and not c.isspace() for c in v)
        has_no_space = not any(c.isspace() for c in v)
        if not has_letter or not has_digit or not has_special or not has_no_space:
            raise ValueError(
                "비밀번호는 영문, 숫자, 특수문자를 모두 포함해야 하며 공백은 허용되지 않습니다."
            )
        return v


class SignUpData(BaseModel):
    url: str = Field(..., description="가입 성공 후 리다이렉트할 프론트엔드 URL")


# 소셜 로그인 (회원가입 포함)
class SocialLoginRequest(BaseModel):
    id_token: Optional[str] = Field(
        default=None, description="OIDC ID 토큰 (Google, Kakao)"
    )
    access_token: Optional[str] = Field(
        default=None, description="OAuth2.0 액세스 토큰 (Naver)"
    )


# 로그인
class LoginRequest(BaseModel):
    email: EmailStr = Field(..., description="로그인할 이메일 주소")
    password: str = Field(..., description="로그인 비밀번호")


class LoginData(BaseModel):
    access_token: str = Field(..., description="발급된 JWT 액세스 토큰")
    refresh_token: str = Field(..., description="발급된 JWT 리프레시 토큰")
    token_type: str = Field(default="Bearer", description="토큰 타입")
    expires_in: int = Field(
        default_factory=lambda: get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        description="액세스 토큰 만료 시간 (초 단위)",
    )
    redirect_url: str = Field(..., description="로그인 성공 후 리다이렉트할 URL")


# JWT 재발급
class TokenRefreshRequest(BaseModel):
    refresh_token: str = Field(..., description="재발급에 사용할 JWT 리프레시 토큰")


class TokenRefreshData(BaseModel):
    access_token: str = Field(..., description="새로 발급된 JWT 액세스 토큰")
    refresh_token: str = Field(..., description="교체된 JWT 리프레시 토큰")
    token_type: str = Field(default="Bearer", description="토큰 타입")
    expires_in: int = Field(
        default_factory=lambda: get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        description="액세스 토큰 만료 시간 (초 단위)",
    )


# 로그아웃
class LogoutData(BaseModel):
    logged_out: bool = Field(..., description="로그아웃 성공 여부")


# 비밀번호 재설정(초기화)
class PasswordResetRequest(BaseModel):
    email: EmailStr = Field(..., description="비밀번호를 재설정할 이메일 주소")
    token: str = Field(..., description="이메일로 수신한 재설정 토큰")
    new_password: str = Field(
        ...,
        min_length=10,
        description="새 비밀번호 (영문/숫자/특수문자 혼합 10자 이상, 공백 불가)",
    )

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        """
        Input:
            v (str): 사용자가 입력한 새 비밀번호

        Output:
            str: 유효성 검증을 통과한 새 비밀번호

        Exception:
            ValueError: 영문(ASCII), 숫자, 특수문자 중 하나라도 없거나 공백이 포함된 경우 발생

        Description:
            - Pydantic v2의 pydantic-core는 Rust regex 크레이트를 사용하여 lookahead를 지원하지 않으므로
              field_validator로 조건을 직접 검증합니다.
            - 한글 등 비ASCII 문자는 영문으로 인정하지 않습니다.
            - 공백은 특수문자로 인정하지 않으며, 비밀번호 내 포함 자체를 금지합니다.
        """
        has_letter = any(c.isascii() and c.isalpha() for c in v)
        has_digit = any(c.isdigit() for c in v)
        has_special = any(not c.isalnum() and not c.isspace() for c in v)
        has_no_space = not any(c.isspace() for c in v)
        if not has_letter or not has_digit or not has_special or not has_no_space:
            raise ValueError(
                "비밀번호는 영문, 숫자, 특수문자를 모두 포함해야 하며 공백은 허용되지 않습니다."
            )
        return v


class PasswordResetData(BaseModel):
    password_updated: bool = Field(..., description="비밀번호 재설정 성공 여부")
