import random
import uuid
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import InternalServerErrorException
from app.domains.auth.exceptions import (
    EmailRateLimitException,
    EmailAlreadyExistsException,
    UserNotFoundByEmailException,
    SocialUserPasswordResetException,
)
from app.models.enums import EmailPurposeEnum, ProviderEnum
from app.models.user import User
from app.domains.auth.tasks import send_email_task


EMAIL_SEND_RATE_LIMIT = 60  # 1분(60초) 동안 동일 이메일로 발송 제한
EMAIL_VERIFY_TTL = 180  # 이메일 인증 코드의 TTL(Time To Live, 유효 기간) (3분)
PASSWORD_RESET_TTL = 1800  # 비밀번호 재설정 토큰의 TTL(Time To Live, 유효 기간) (30분)


async def process_email_sending(
    db: AsyncSession, redis: Redis, email: str, purpose: EmailPurposeEnum
) -> None:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - redis (Redis): 비동기 레디스 클라이언트
        - email (str): 사용자가 입력한 이메일
        - purpose (EmailPurposeEnum): 이메일 발송 목적(회원가입, 비밀번호 재설정)
    Output:
        - None: 발송 처리가 정상적으로 완료되면 반환값 없음
    Exception:
        - AppBaseException(429): 1분 이내에 이메일 발송을 재요청한 경우
        - AppBaseException(400): 회원가입 시 이미 존재하는 이메일인 경우
        - AppBaseException(400): 비밀번호 재설정 시 가입되지 않았거나 소셜 계정인 경우
    Description: 이메일 발송 전 1분 Rate Limiting을 확인하고, 목적에 맞는 DB 상태 검증 및 Redis 키(auth:...)를 적재한 뒤 Celery 발송 큐를 호출합니다.
    """
    # 이메일 발송 Rate Limiting 검증 (1분에 1회 제한)
    rate_limit_key = f"auth:rate_limit:email_send:{email}"
    is_limited = await redis.get(rate_limit_key)

    if is_limited:
        raise EmailRateLimitException()

    # 유저 정보 조회
    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    # 회원가입인 경우 이미 존재하는 이메일인지 검증
    if purpose == EmailPurposeEnum.SIGNUP:
        if user:
            raise EmailAlreadyExistsException()

        # 6자리 난수 생성 및 Redis 적재
        code = str(random.randint(100000, 999999))
        verify_key = f"auth:email_verify:{email}"

        async with redis.pipeline(transaction=True) as pipe:
            pipe.set(rate_limit_key, "1", ex=EMAIL_SEND_RATE_LIMIT)
            pipe.set(verify_key, code, ex=EMAIL_VERIFY_TTL)
            await pipe.execute()

        try:
            # Celery 태스크 발행
            send_email_task.delay(email=email, purpose=purpose.value, payload=code)
        except Exception:
            # 브로커(Redis) 연결 장애 등으로 태스크 등록 자체가 실패한 경우
            # 즉시 Redis 데이터를 롤백하여 유저의 재시도를 보장
            async with redis.pipeline() as pipe:
                pipe.delete(rate_limit_key)
                pipe.delete(verify_key)
                await pipe.execute()
            raise InternalServerErrorException(
                detail="서버 내부 오류로 메일 발송 예약에 실패했습니다."
            )

    # 비밀번호 재설정인 경우 가입되지 않은 이메일인지 검증
    elif purpose == EmailPurposeEnum.PASSWORD_RESET:
        if not user:
            raise UserNotFoundByEmailException()

        if user.provider != ProviderEnum.LOCAL:
            raise SocialUserPasswordResetException()

        # 고유 토큰 생성 및 Redis 적재
        token = str(uuid.uuid4())
        storage_key = f"auth:password_reset:{email}"

        async with redis.pipeline(transaction=True) as pipe:
            pipe.set(rate_limit_key, "1", ex=EMAIL_SEND_RATE_LIMIT)
            pipe.set(storage_key, token, ex=PASSWORD_RESET_TTL)
            await pipe.execute()

        try:
            # Celery 태스크 발행
            send_email_task.delay(email=email, purpose=purpose.value, payload=token)
        except Exception:
            # 브로커(Redis) 연결 장애 등으로 태스크 등록 자체가 실패한 경우
            # 즉시 Redis 데이터를 롤백하여 유저의 재시도를 보장
            async with redis.pipeline() as pipe:
                pipe.delete(rate_limit_key)
                pipe.delete(storage_key)
                await pipe.execute()
            raise InternalServerErrorException(
                detail="서버 내부 오류로 메일 발송 예약에 실패했습니다."
            )
