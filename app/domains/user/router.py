import uuid

from fastapi import APIRouter, Body, Depends, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.core.schemas import BaseResponse
from app.core.dependencies import get_current_user_uuid
from app.db.session import get_db
from app.domains.user.schemas import WithdrawalRequest, WithdrawalData
from app.domains.user.service import process_withdrawal

router = APIRouter()


@router.delete(
    "/me",
    response_model=BaseResponse[WithdrawalData],
    status_code=status.HTTP_200_OK,
)
async def withdraw_user(
    payload: WithdrawalRequest = Body(default_factory=WithdrawalRequest),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> BaseResponse[WithdrawalData]:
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
        - BaseResponse[WithdrawalData]: 탈퇴 처리 결과 (is_deleted=True)

    Exception:
        - MissingTokenException(401): Authorization 헤더가 없는 경우
        - AlreadyWithdrawnException(400): 이미 탈퇴한 계정인 경우

    Description:
        - DB Soft Delete(email/nickname 마스킹, deleted_at 설정), Redis 세션 삭제,
          소셜 OAuth Revoke를 순서대로 수행합니다.
    """
    await process_withdrawal(db=db, redis=redis, user_id=user_id, payload=payload)
    return BaseResponse(data=WithdrawalData(is_deleted=True))
