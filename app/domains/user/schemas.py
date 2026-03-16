import uuid
from datetime import datetime
from pydantic import BaseModel, Field, field_validator


# 닉네임 변경
class NicknameUpdateRequest(BaseModel):
    nickname: str = Field(..., description="변경할 닉네임")

    @field_validator("nickname")
    @classmethod
    def validate_nickname(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("닉네임은 공백만으로 구성할 수 없습니다.")
        if not (1 <= len(stripped) <= 20):
            raise ValueError("닉네임은 1자 이상 20자 이하여야 합니다.")
        return stripped


# 내정보 조회
class UserProfileData(BaseModel):
    user_id: uuid.UUID = Field(..., description="유저 UUID")
    email: str = Field(..., description="이메일")
    nickname: str = Field(..., description="닉네임")
    profile_url: str | None = Field(None, description="프로필 이미지 URL")
    created_at: datetime = Field(..., description="가입일시")


# 회원 탈퇴
class WithdrawalRequest(BaseModel):
    """
    - KAKAO: 프론트엔드 SDK로 획득한 카카오 access_token 전달 (OIDC 로그인 시 ID 토큰과 함께 발급됨)
    - NAVER: 프론트엔드 SDK로 확보한 네이버 access_token 전달
    - GOOGLE / LOCAL: None (body 없이 요청)
    """

    social_access_token: str | None = Field(None, description="소셜 access_token")
