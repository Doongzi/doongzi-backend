from fastapi import APIRouter, Depends, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.core.redis import get_cache_redis
from app.core.schemas import BaseResponse
from app.core.dependencies import get_current_user_id
from app.domains.auth.schemas import (
    EmailSendRequest,
    EmailSendData,
    EmailVerifyRequest,
    RandomNicknameData,
    SignUpRequest,
    SocialLoginRequest,
    LoginRequest,
    LoginData,
    TokenRefreshRequest,
    TokenRefreshData,
    PasswordResetTokenVerifyRequest,
    PasswordResetRequest,
)
from app.domains.auth.service import (
    process_email_sending,
    EMAIL_VERIFY_TTL,
    PASSWORD_RESET_TTL,
    verify_email_code,
    generate_random_nickname,
    process_signup,
    process_login,
    process_google_login,
    process_kakao_login,
    process_naver_login,
    reissue_access_token,
    process_logout,
    verify_password_reset_token,
    reset_password_by_token,
)
from app.models.enums import EmailPurposeEnum, ProviderEnum

router = APIRouter()


def _get_client_ip(request: Request) -> str | None:
    # Proxy header normalization should be handled by the trusted ASGI/proxy layer.
    return request.client.host if request.client else None


@router.post(
    "/email/send",
    response_model=BaseResponse[EmailSendData],
    status_code=status.HTTP_200_OK,
)
async def send_email(
    request: EmailSendRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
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


@router.post(
    "/email/verify",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def verify_email(
    http_request: Request,
    request: EmailVerifyRequest,
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[None]:
    """
    Input:
        - request (EmailVerifyRequest): 인증 요청 이메일 및 6자리 인증 코드
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[None]: 인증 성공 응답 (data 없음)

    Exception:
        - AppBaseException(404): 인증 코드가 존재하지 않거나 만료된 경우
        - AppBaseException(400): 인증 코드가 일치하지 않는 경우

    Description:
        - 사용자가 입력한 6자리 코드를 Redis에 저장된 코드와 비교하여 이메일 인증을 완료하는 API입니다.
    """
    await verify_email_code(
        redis=redis,
        email=request.email,
        code=request.code,
        client_ip=_get_client_ip(http_request),
    )
    return BaseResponse()


@router.get(
    "/nickname/random",
    response_model=BaseResponse[RandomNicknameData],
    status_code=status.HTTP_200_OK,
)
async def get_random_nickname(
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[RandomNicknameData]:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
    Output:
        BaseResponse[RandomNicknameData]: 생성된 랜덤 닉네임 데이터가 담긴 표준 응답 객체
    Exception:
        None
    Description:
        회원가입 시 사용자에게 제안할 고유한 랜덤 닉네임(형용사+새 이름+3자리 난수)을 생성하여 반환합니다.
        내부적으로 DB 중복 검사를 거친 안전한 닉네임이 제공됩니다.
    """
    nickname = await generate_random_nickname(db=db)

    return BaseResponse(data=RandomNicknameData(nickname=nickname))


@router.post(
    "/signup",
    response_model=BaseResponse[LoginData],
    status_code=status.HTTP_201_CREATED,
)
async def signup(
    request: SignUpRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[LoginData]:
    """
    Input:
        - request (SignUpRequest): 이메일, 비밀번호, 닉네임, 생년월일
        - db (AsyncSession): 데이터베이스 세션
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[LoginData]: 액세스 토큰, 리프레시 토큰, Nest 존재 여부

    Exception:
        - 비즈니스 로직(process_signup) 내 예외 위임

    Description:
        - 로컬 회원가입을 처리하는 API입니다.
        - 소셜 로그인과 동일하게 가입 즉시 토큰을 발급하여 자동 로그인을 처리합니다.
    """
    access_token, refresh_token, has_nest = await process_signup(
        db=db, redis=redis, payload=request
    )

    return BaseResponse(
        status=status.HTTP_201_CREATED,
        message="Created",
        data=LoginData(
            access_token=access_token,
            refresh_token=refresh_token,
            has_nest=has_nest,
            is_new_user=True,
        ),
    )


@router.post(
    "/login",
    response_model=BaseResponse[LoginData],
    status_code=status.HTTP_200_OK,
)
async def login(
    http_request: Request,
    request: LoginRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[LoginData]:
    """
    Input:
        - request (LoginRequest): 이메일, 비밀번호
        - db (AsyncSession): 데이터베이스 세션
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[LoginData]: 액세스 토큰, 리프레시 토큰, Nest 존재 여부

    Exception:
        - 비즈니스 로직(process_login) 내 예외 위임

    Description:
        - 로컬 로그인을 처리하는 API입니다.
        - 성공 시 JWT 토큰 쌍과 Nest 존재 여부를 반환합니다.
        - 리프레시 토큰은 Redis 화이트리스트에 저장됩니다.
    """
    access_token, refresh_token, has_nest = await process_login(
        db=db, redis=redis, payload=request, client_ip=_get_client_ip(http_request)
    )

    return BaseResponse(
        data=LoginData(
            access_token=access_token,
            refresh_token=refresh_token,
            has_nest=has_nest,
        )
    )


@router.post(
    "/login/{provider}",
    response_model=BaseResponse[LoginData],
    status_code=status.HTTP_200_OK,
)
async def social_login(
    provider: ProviderEnum,
    request: SocialLoginRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[LoginData]:
    """
    Input:
        - provider (ProviderEnum): 소셜 제공자
        - request (SocialLoginRequest): 발급받은 OIDC ID 토큰
        - db (AsyncSession): 데이터베이스 세션
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[LoginData]: 둥지의 액세스 토큰, 리프레시 토큰, Nest 존재 여부

    Exception:
        - 422 Unprocessable Entity: 미지원 소셜 제공자(예: FACEBOOK) 요청 시 자동 반환
        - 각 소셜 비즈니스 로직(서비스 레이어) 내 예외 위임

    Description:
        - 전달받은 소셜 프로바이더에 따라 전용 비즈니스 로직으로 분기하여 로그인을 처리합니다.
        - 응답 규격은 로컬 로그인(/login)과 동일합니다.
    """
    if provider == ProviderEnum.GOOGLE:
        access_token, refresh_token, has_nest, is_new_user = await process_google_login(
            db=db, redis=redis, payload=request
        )
    elif provider == ProviderEnum.KAKAO:
        access_token, refresh_token, has_nest, is_new_user = await process_kakao_login(
            db=db, redis=redis, payload=request
        )
    elif provider == ProviderEnum.NAVER:
        access_token, refresh_token, has_nest, is_new_user = await process_naver_login(
            db=db, redis=redis, payload=request
        )
    else:
        raise ValueError(f"지원하지 않는 소셜 로그인 방식입니다: {provider}")

    return BaseResponse(
        data=LoginData(
            access_token=access_token,
            refresh_token=refresh_token,
            has_nest=has_nest,
            is_new_user=is_new_user,
        )
    )


@router.post(
    "/token/refresh",
    response_model=BaseResponse[TokenRefreshData],
    status_code=status.HTTP_200_OK,
)
async def refresh_token(
    request: TokenRefreshRequest,
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[TokenRefreshData]:
    """
    Input:
        - request (TokenRefreshRequest): 리프레시 토큰
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[TokenRefreshData]: 새로 발급된 액세스 토큰 및 교체된 리프레시 토큰

    Exception:
        - UnauthorizedException(401): 토큰이 만료되었거나 유효하지 않은 경우

    Description:
        - 리프레시 토큰을 검증하여 액세스 토큰과 리프레시 토큰을 모두 재발급(Rotation)하는 API입니다.
    """
    new_access_token, new_refresh_token = await reissue_access_token(
        redis=redis, refresh_token=request.refresh_token
    )

    return BaseResponse(
        data=TokenRefreshData(
            access_token=new_access_token,
            refresh_token=new_refresh_token,
        )
    )


@router.post(
    "/logout",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def logout(
    redis: Redis = Depends(get_cache_redis),
    user_id: str = Depends(get_current_user_id),
) -> BaseResponse[None]:
    """
    Input:
        - redis (Redis): 레디스 클라이언트
        - user_id (str): Authorization 헤더 액세스 토큰에서 추출한 유저 ID

    Output:
        - BaseResponse[None]: 로그아웃 성공 응답 (data 없음)

    Exception:
        - UnauthorizedException(401): 액세스 토큰이 없거나 유효하지 않은 경우

    Description:
        - Redis 화이트리스트에서 리프레시 토큰을 삭제하여 토큰 재발급을 차단합니다.
        - 액세스 토큰은 Stateless JWT로 자연 만료에 맡깁니다.
    """
    await process_logout(redis=redis, user_id=user_id)
    return BaseResponse()


@router.post(
    "/password/token/verify",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def verify_password_token(
    http_request: Request,
    request: PasswordResetTokenVerifyRequest,
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[None]:
    """
    Input:
        - request (PasswordResetTokenVerifyRequest): 이메일, 재설정 토큰
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[None]: 토큰 검증 성공 응답 (data 없음)

    Exception:
        - PasswordResetTokenNotFoundException(404): 토큰이 존재하지 않거나 만료된 경우
        - InvalidPasswordResetTokenException(401): 토큰이 저장된 값과 일치하지 않는 경우

    Description:
        - 비밀번호 재설정 전 토큰의 유효성만 사전 검증하는 API입니다.
        - 토큰을 삭제하지 않으므로 이후 /password/reset 요청에서 재사용 가능합니다.
    """
    await verify_password_reset_token(
        redis=redis,
        email=request.email,
        token=request.token,
        client_ip=_get_client_ip(http_request),
    )
    return BaseResponse()


@router.post(
    "/password/reset",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def reset_password(
    http_request: Request,
    request: PasswordResetRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[None]:
    """
    Input:
        - request (PasswordResetRequest): 이메일, 재설정 토큰, 새 비밀번호
        - db (AsyncSession): 데이터베이스 세션
        - redis (Redis): 레디스 클라이언트

    Output:
        - BaseResponse[None]: 비밀번호 재설정 성공 응답 (data 없음)

    Exception:
        - 비즈니스 로직(reset_password_by_token) 내 예외 위임

    Description:
        - 이메일로 수신한 UUID 토큰을 검증하여 새 비밀번호를 설정하는 API입니다.
        - 토큰은 단일 사용 후 즉시 삭제됩니다.
    """
    await reset_password_by_token(
        db=db,
        redis=redis,
        email=request.email,
        token=request.token,
        new_password=request.new_password,
        client_ip=_get_client_ip(http_request),
    )
    return BaseResponse()
