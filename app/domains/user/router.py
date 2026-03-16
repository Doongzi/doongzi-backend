import uuid

from fastapi import APIRouter, Body, Depends, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.core.schemas import BaseResponse
from app.core.dependencies import get_current_user_uuid
from app.db.session import get_db
from app.domains.user.schemas import (
    NicknameUpdateRequest,
    UserProfileData,
    WithdrawalRequest,
)
from app.domains.user.service import (
    get_user_profile,
    process_withdrawal,
    update_nickname,
)

router = APIRouter()


@router.get(
    "/me",
    response_model=BaseResponse[UserProfileData],
    status_code=status.HTTP_200_OK,
)
async def get_my_profile(
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[UserProfileData]:
    """
    Input:
        user_id (uuid.UUID): 인증된 유저의 UUID (토큰 의존성 주입)
        db (AsyncSession): 데이터베이스 세션
    Output:
        BaseResponse[UserProfileData]: 내 정보 조회 결과
    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        UserNotFoundException(404): DB에서 유저를 찾을 수 없는 경우
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우
    Description:
        요청 헤더의 JWT 액세스 토큰을 검증하여 현재 로그인한 유저의 프로필 정보를 반환합니다.
    """
    user = await get_user_profile(db=db, user_id=user_id)

    return BaseResponse(
        data=UserProfileData(
            user_id=user.id,
            email=user.email,
            nickname=user.nickname,
            profile_url=user.profile_url,
            created_at=user.created_at,
        )
    )


@router.patch(
    "/me/nickname",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def update_my_nickname(
    payload: NicknameUpdateRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[None]:
    """
    Input:
        payload (NicknameUpdateRequest): 변경할 닉네임
        user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        db (AsyncSession): 데이터베이스 세션
    Output:
        BaseResponse[None]: 닉네임 변경 성공 응답 (data 없음)
    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        UserNotFoundException(404): DB에서 유저를 찾을 수 없는 경우
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우
        NicknameDuplicateException(409): 이미 사용 중인 닉네임인 경우
    Description:
        인증된 유저의 닉네임을 변경합니다. 닉네임은 1~20자이며 공백만으로 구성할 수 없습니다.
    """
    await update_nickname(db=db, user_id=user_id, nickname=payload.nickname)
    return BaseResponse()


@router.delete(
    "/me",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def withdraw_user(
    payload: WithdrawalRequest = Body(default_factory=WithdrawalRequest),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> BaseResponse[None]:
    """
    회원 탈퇴 API입니다.

    Input:
        - payload (WithdrawalRequest): 탈퇴 요청 데이터
          KAKAO/NAVER 계정은 social_access_token 필드에 소셜 access_token을 포함해야 합니다.
          GOOGLE / LOCAL 계정은 body 없이 요청합니다.
        - user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        - db (AsyncSession): 데이터베이스 세션
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[None]: 탈퇴 성공 응답 (data 없음)

    Exception:
        - MissingTokenException(401): Authorization 헤더가 없는 경우
        - AlreadyWithdrawnException(400): 이미 탈퇴한 계정인 경우

    Description:
        - DB Soft Delete(email/nickname 마스킹, deleted_at 설정), Redis 세션 삭제,
          소셜 OAuth Revoke를 순서대로 수행합니다.
    """
    await process_withdrawal(db=db, redis=redis, user_id=user_id, payload=payload)
    return BaseResponse()
