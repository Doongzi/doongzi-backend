import uuid
from datetime import datetime
from pydantic import BaseModel, Field, field_validator

from app.core.validators import validate_nickname, validate_password
from app.models.enums import ProviderEnum


# 닉네임 변경
class NicknameUpdateRequest(BaseModel):
    nickname: str = Field(..., description="변경할 닉네임 (2~20자)")

    @field_validator("nickname")
    @classmethod
    def _validate_nickname(cls, v: str) -> str:
        return validate_nickname(v)


# 비밀번호 변경
class PasswordUpdateRequest(BaseModel):
    current_password: str = Field(..., description="현재 비밀번호")
    new_password: str = Field(
        ...,
        min_length=10,
        description="새 비밀번호 (영문/숫자/특수문자 혼합 10자 이상, 공백 불가)",
    )

    @field_validator("new_password")
    @classmethod
    def _validate_new_password(cls, v: str) -> str:
        return validate_password(v)


# 프로필 사진 변경
_ALLOWED_IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}


class ProfileImagePresignedUrlRequest(BaseModel):
    content_type: str = Field(
        ..., description="업로드할 이미지 MIME 타입 (image/jpeg, image/png, image/webp)"
    )

    @field_validator("content_type")
    @classmethod
    def _validate_content_type(cls, v: str) -> str:
        if v not in _ALLOWED_IMAGE_CONTENT_TYPES:
            raise ValueError(
                "허용되지 않는 이미지 형식입니다. (image/jpeg, image/png, image/webp)"
            )
        return v


class ProfileImagePresignedUrlData(BaseModel):
    upload_url: str = Field(..., description="S3 presigned PUT URL (10분 유효)")
    profile_url: str = Field(
        ..., description="업로드 완료 후 DB에 저장할 S3 오브젝트 URL"
    )
    s3_key: str = Field(..., description="S3 오브젝트 키 (DB 저장 요청 시 함께 전송)")


class ProfileImageUpdateRequest(BaseModel):
    profile_url: str = Field(..., description="S3에 업로드된 이미지의 오브젝트 URL")
    s3_key: str = Field(..., description="presigned URL 발급 시 수신한 S3 오브젝트 키")


# 내정보 조회
class UserProfileData(BaseModel):
    user_id: uuid.UUID = Field(..., description="유저 UUID")
    email: str = Field(..., description="이메일")
    nickname: str = Field(..., description="닉네임")
    profile_url: str | None = Field(None, description="프로필 이미지 URL")
    provider: ProviderEnum = Field(
        ..., description="가입 방식 (LOCAL, GOOGLE, KAKAO, NAVER)"
    )
    created_at: datetime = Field(..., description="가입일시")
    marketing_agreed: bool = Field(..., description="마케팅 정보 수신 동의 여부")


# 마케팅 동의 변경
class MarketingConsentUpdateRequest(BaseModel):
    marketing_agreed: bool = Field(..., description="변경할 마케팅 정보 수신 동의 여부")


# 회원 탈퇴
class WithdrawalRequest(BaseModel):
    """
    - KAKAO: 프론트엔드 SDK로 획득한 카카오 access_token 전달 (OIDC 로그인 시 ID 토큰과 함께 발급됨)
    - NAVER: 프론트엔드 SDK로 확보한 네이버 access_token 전달
    - GOOGLE / LOCAL: None (body 없이 요청)
    """

    social_access_token: str | None = Field(None, description="소셜 access_token")
