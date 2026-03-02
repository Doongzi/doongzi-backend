from fastapi import APIRouter, Depends, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.core.redis import get_redis
from app.core.schemas import BaseResponse
from app.domains.auth.schemas import EmailSendRequest, EmailSendData
from app.domains.auth.service import (
    process_email_sending,
    EMAIL_VERIFY_TTL,
    PASSWORD_RESET_TTL,
)
from app.models.enums import EmailPurposeEnum

router = APIRouter()


@router.post(
    "/email/send",
    response_model=BaseResponse[EmailSendData],
    status_code=status.HTTP_200_OK,
)
async def send_email(
    request: EmailSendRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> BaseResponse[EmailSendData]:
    """
    Input:
        - request (EmailSendRequest): 이메일 및 발송 목적 데이터
        - db (AsyncSession): 데이터베이스 세션
        - redis (Redis): 레디스 클라이언트

    Output: EmailSendResponse: 발송 성공 메시지 및 만료 시간 데이터

    Exception: 비즈니스 로직(process_email_sending) 내 예외 위임

    Description: 이메일 인증 코드 또는 비밀번호 재설정 링크 발송을 요청하는 API입니다.
    """
    await process_email_sending(
        db=db, redis=redis, email=request.email, purpose=request.purpose
    )

    # 목적에 따라 응답할 만료 시간(TTL) 분기
    if request.purpose == EmailPurposeEnum.SIGNUP:
        expires_in = EMAIL_VERIFY_TTL
    elif request.purpose == EmailPurposeEnum.PASSWORD_RESET:
        expires_in = PASSWORD_RESET_TTL

    return BaseResponse(data=EmailSendData(expires_in_sec=expires_in))
