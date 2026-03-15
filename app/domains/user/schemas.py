import uuid
from datetime import datetime
from pydantic import BaseModel


# 내정보 조회
class UserProfileData(BaseModel):
    user_id: uuid.UUID
    email: str
    nickname: str
    profile_url: str | None
    created_at: datetime


# 회원 탈퇴
class WithdrawalRequest(BaseModel):
    """
    - KAKAO: 프론트엔드 SDK로 획득한 카카오 access_token 전달 (OIDC 로그인 시 ID 토큰과 함께 발급됨)
    - NAVER: 프론트엔드 SDK로 확보한 네이버 access_token 전달
    - GOOGLE / LOCAL: None (body 없이 요청)
    """

    social_access_token: str | None = None
