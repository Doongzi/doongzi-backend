from datetime import date
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, field_validator
from app.core.config import get_settings
from app.core.validators import validate_nickname, validate_password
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
    nickname: str = Field(..., description="사용자 닉네임 (2~20자)")
    birth: date = Field(..., description="YYYY-MM-DD 형식의 생년월일")
    terms_agreed: bool = Field(..., description="서비스 이용약관 동의 여부 (필수)")
    privacy_agreed: bool = Field(
        ..., description="개인정보 수집 및 이용 동의 여부 (필수)"
    )
    marketing_agreed: bool = Field(
        default=False, description="마케팅 정보 수신 동의 여부 (선택)"
    )

    @field_validator("terms_agreed")
    @classmethod
    def _validate_terms_agreed(cls, v: bool) -> bool:
        if not v:
            raise ValueError("서비스 이용약관에 동의해야 합니다.")
        return v

    @field_validator("privacy_agreed")
    @classmethod
    def _validate_privacy_agreed(cls, v: bool) -> bool:
        if not v:
            raise ValueError("개인정보 수집 및 이용에 동의해야 합니다.")
        return v

    @field_validator("password")
    @classmethod
    def _validate_password(cls, v: str) -> str:
        return validate_password(v)

    @field_validator("nickname")
    @classmethod
    def _validate_nickname(cls, v: str) -> str:
        return validate_nickname(v)


# 소셜 로그인 (회원가입 포함)
class SocialLoginRequest(BaseModel):
    id_token: Optional[str] = Field(
        default=None, description="OIDC ID 토큰 (Google, Kakao)"
    )
    nonce: Optional[str] = Field(
        default=None, description="OIDC nonce 파라미터 (Google, Kakao ID 토큰 검증용)"
    )
    code: Optional[str] = Field(
        default=None, description="OAuth2.0 인가 코드 (Kakao, Naver)"
    )
    state: Optional[str] = Field(
        default=None, description="OAuth2.0 state 파라미터 (Naver 토큰 교환 시 필요)"
    )
    redirect_uri: Optional[str] = Field(
        default=None,
        description="OAuth2.0 redirect_uri (Kakao, Naver 토큰 교환 시 인가 요청과 동일해야 함)",
    )
    terms_agreed: bool = Field(
        default=False, description="서비스 이용약관 동의 여부 (신규 가입 시 필수)"
    )
    privacy_agreed: bool = Field(
        default=False, description="개인정보 수집 및 이용 동의 여부 (신규 가입 시 필수)"
    )
    marketing_agreed: bool = Field(
        default=False, description="마케팅 정보 수신 동의 여부 (선택)"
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
    has_nest: bool = Field(..., description="Nest(집 주소) 등록 여부")
    is_new_user: bool = Field(default=False, description="신규 가입 여부")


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


# 비밀번호 재설정 토큰 검증
class PasswordResetTokenVerifyRequest(BaseModel):
    email: EmailStr = Field(..., description="비밀번호를 재설정할 이메일 주소")
    token: str = Field(..., description="이메일로 수신한 재설정 토큰")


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
    def _validate_new_password(cls, v: str) -> str:
        return validate_password(v)
