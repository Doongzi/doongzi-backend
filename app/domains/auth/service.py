import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import date
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from redis.exceptions import RedisError

import httpx
import jwt
from jwt import PyJWKClient
from google.oauth2 import id_token
from google.auth.transport import requests

from app.core.exceptions import (
    AppBaseException,
    InternalServerErrorException,
    InvalidTokenException,
    WrongTokenTypeException,
)
from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    verify_token,
)
from app.domains.auth.exceptions import (
    EmailRateLimitException,
    LoginRateLimitException,
    VerificationRateLimitException,
    EmailAlreadyExistsException,
    UserNotFoundByEmailException,
    SocialUserPasswordResetException,
    VerificationCodeNotFoundException,
    InvalidVerificationCodeException,
    UnderAgeSignupException,
    EmailNotVerifiedException,
    NicknameAlreadyExistsException,
    InvalidCredentialsException,
    SocialLoginAttemptException,
    PasswordResetTokenNotFoundException,
    InvalidPasswordResetTokenException,
    OAuthPermissionDeniedException,
    LocalAccountAlreadyExistsException,
    OAuthSessionExpiredException,
)
from app.domains.user.exceptions import AlreadyWithdrawnException
from app.domains.auth.schemas import SignUpRequest, LoginRequest, SocialLoginRequest
from app.models.enums import EmailPurposeEnum, ProviderEnum
from app.models.user import User
from app.models.nest import Nest
from app.domains.auth.tasks import send_email_task
from app.core.config import get_settings

logger = logging.getLogger("auth.service")

_DUMMY_PASSWORD_HASH = "$2b$12$CtQH64hsPt/TMSAzCMT0M.5j7/ssDG8O2Ay5lA6y7QyP8h.N1Y.Na"

# Lua 스크립트: 저장된 토큰 검증 + 새 토큰 저장을 원자적으로 처리 (경쟁 상태 방지)
_ROTATE_TOKEN_SCRIPT = """
local stored = redis.call('GET', KEYS[1])
if stored == false then return 0 end
if stored ~= ARGV[1] then return -1 end
redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
return 1
"""

# Lua 스크립트: 비밀번호 재설정 토큰 검증 + 삭제를 원자적으로 처리 (단일 사용 보장)
_VALIDATE_AND_DELETE_TOKEN_SCRIPT = """
local stored = redis.call('GET', KEYS[1])
if stored == false then return 0 end
if stored ~= ARGV[1] then return -1 end
redis.call('DEL', KEYS[1])
return 1
"""

EMAIL_SEND_RATE_LIMIT = 60  # 1분(60초) 동안 동일 이메일로 발송 제한
EMAIL_VERIFY_TTL = 180  # 이메일 인증 코드의 TTL(Time To Live, 유효 기간) (3분)
PASSWORD_RESET_TTL = 1800  # 비밀번호 재설정 토큰의 TTL(Time To Live, 유효 기간) (30분)
SIGNUP_VERIFY_TTL = 1800  # 이메일 인증 후 회원가입 시 유효시간
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_SECONDS = 300
VERIFICATION_FAILURE_LIMIT = 5
VERIFICATION_FAILURE_WINDOW_SECONDS = 300
REFRESH_TOKEN_TTL = (
    get_settings().refresh_token_expire_seconds
)  # Redis 리프레시 토큰의 TTL (초 단위)
KAKAO_TOKEN_URL = "https://kauth.kakao.com/oauth/token"
KAKAO_JWKS_URL = "https://kauth.kakao.com/.well-known/jwks.json"


def _login_failure_key(email: str, client_ip: str | None) -> str:
    normalized_email = email.strip().lower()
    normalized_ip = (client_ip or "unknown").strip() or "unknown"
    key_material = f"{normalized_ip}:{normalized_email}".encode()
    return f"auth:login_fail:{hashlib.sha256(key_material).hexdigest()}"


def _verification_failure_key(scope: str, email: str, client_ip: str | None) -> str:
    normalized_scope = scope.strip().lower()
    normalized_email = email.strip().lower()
    normalized_ip = (client_ip or "unknown").strip() or "unknown"
    key_material = f"{normalized_scope}:{normalized_ip}:{normalized_email}".encode()
    return f"auth:verification_fail:{hashlib.sha256(key_material).hexdigest()}"


async def _ensure_login_rate_limit_allowed(
    redis: Redis, email: str, client_ip: str | None
) -> None:
    try:
        current = await redis.get(_login_failure_key(email, client_ip))
        if current is not None and int(current) >= LOGIN_FAILURE_LIMIT:
            raise LoginRateLimitException()
    except LoginRateLimitException:
        raise
    except (RedisError, TypeError, ValueError) as exc:
        logger.warning("로그인 rate limit 확인 실패 - fail-open: %s", exc)


async def _record_login_failure(
    redis: Redis, email: str, client_ip: str | None
) -> None:
    try:
        key = _login_failure_key(email, client_ip)
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, LOGIN_FAILURE_WINDOW_SECONDS)
    except RedisError as exc:
        logger.warning("로그인 실패 카운터 기록 실패 - fail-open: %s", exc)


async def _clear_login_failures(
    redis: Redis, email: str, client_ip: str | None
) -> None:
    try:
        await redis.delete(_login_failure_key(email, client_ip))
    except RedisError as exc:
        logger.warning("로그인 실패 카운터 삭제 실패 - fail-open: %s", exc)


async def _ensure_verification_rate_limit_allowed(
    redis: Redis, scope: str, email: str, client_ip: str | None
) -> None:
    try:
        current = await redis.get(_verification_failure_key(scope, email, client_ip))
        if current is not None and int(current) >= VERIFICATION_FAILURE_LIMIT:
            raise VerificationRateLimitException()
    except VerificationRateLimitException:
        raise
    except (RedisError, TypeError, ValueError) as exc:
        logger.warning("인증 rate limit 확인 실패 - fail-open: %s", exc)


async def _record_verification_failure(
    redis: Redis, scope: str, email: str, client_ip: str | None
) -> None:
    try:
        key = _verification_failure_key(scope, email, client_ip)
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, VERIFICATION_FAILURE_WINDOW_SECONDS)
    except RedisError as exc:
        logger.warning("인증 실패 카운터 기록 실패 - fail-open: %s", exc)


async def _clear_verification_failures(
    redis: Redis, scope: str, email: str, client_ip: str | None
) -> None:
    try:
        await redis.delete(_verification_failure_key(scope, email, client_ip))
    except RedisError as exc:
        logger.warning("인증 실패 카운터 제거 실패 - fail-open: %s", exc)


async def _exchange_kakao_code_for_id_token(payload: SocialLoginRequest) -> str:
    if not payload.code or not payload.redirect_uri:
        raise OAuthPermissionDeniedException()

    settings = get_settings()
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            token_response = await client.post(
                KAKAO_TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "client_id": settings.KAKAO_CLIENT_ID,
                    "redirect_uri": payload.redirect_uri,
                    "code": payload.code,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError:
        raise OAuthSessionExpiredException()

    if token_response.status_code != 200:
        raise OAuthSessionExpiredException()

    try:
        token_data = token_response.json()
    except ValueError:
        raise OAuthSessionExpiredException()
    kakao_id_token = token_data.get("id_token")
    if not kakao_id_token:
        raise OAuthSessionExpiredException()

    return kakao_id_token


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
        - EmailRateLimitException(429): 1분 이내에 이메일 발송을 재요청한 경우
        - EmailAlreadyExistsException(400): 회원가입 시 이미 존재하는 이메일인 경우
        - UserNotFoundByEmailException(404): 비밀번호 재설정 시 가입되지 않은 이메일인 경우
        - SocialUserPasswordResetException(400): 비밀번호 재설정 시 소셜 계정인 경우
        - InternalServerErrorException(500): 브로커 연결 장애 등 예측하지 못한 시스템 에러 발생 시

    Description:
        - 이메일 발송 전 Redis SET NX를 이용해 원자적으로 1분 Rate Limiting을 확인합니다.
        - 목적에 맞는 DB 상태 검증 후, 안전한 난수(secrets) 또는 UUID를 생성해 Redis에 적재하고 Celery 큐를 호출합니다.
        - 예외 발생 시 Rate Limit 키와 스토리지 키를 파이프라인으로 롤백하여 유저의 재시도를 보장합니다.
        - 롤백 파이프라인 자체가 실패해도 원래 예외를 우선 처리합니다.
    """
    rate_limit_key = f"auth:rate_limit:email_send:{email}"

    # 이메일 발송 Rate Limit 검증 (1분에 1회 제한)
    was_set = await redis.set(rate_limit_key, "1", ex=EMAIL_SEND_RATE_LIMIT, nx=True)
    if not was_set:
        raise EmailRateLimitException()

    try:
        # 유저 정보 조회
        stmt = select(User).where(User.email == email)
        result = await db.execute(stmt)
        user = result.scalar_one_or_none()

        # 회원가입인 경우 이미 존재하는 이메일인지 검증
        if purpose == EmailPurposeEnum.SIGNUP:
            if user:
                raise EmailAlreadyExistsException()

            # 6자리 난수 생성(100000~999999)
            payload = str(secrets.randbelow(900000) + 100000)
            storage_key = f"auth:email_verify:{email}"
            ttl = EMAIL_VERIFY_TTL

        # 비밀번호 재설정인 경우 가입되지 않은 이메일인지 검증
        elif purpose == EmailPurposeEnum.PASSWORD_RESET:
            if not user:
                raise UserNotFoundByEmailException()

            if user.provider != ProviderEnum.LOCAL:
                raise SocialUserPasswordResetException()

            # 고유 토큰 생성
            payload = str(uuid.uuid4())
            storage_key = f"auth:password_reset:{email}"
            ttl = PASSWORD_RESET_TTL

        else:
            raise ValueError("지원하지 않는 이메일 발송 목적입니다.")

        # 생성된 인증/검증 키를 Redis에 적재 (Rate Limit 키는 이미 적재됨)
        await redis.set(storage_key, payload, ex=ttl)

        # Celery 태스크 발행
        send_email_task.delay(email=email, purpose=purpose, payload=payload)

    except Exception as e:
        # 비즈니스 예외(400)나 Celery 브로커 장애 발생 시,
        # 이미 설정된 Rate Limit 키와 스토리지 키를 즉시 삭제(롤백)하여 유저의 재시도를 보장합니다.
        try:
            async with redis.pipeline() as pipe:
                pipe.delete(rate_limit_key)
                if "storage_key" in locals():
                    pipe.delete(storage_key)
                await pipe.execute()
        except Exception as rollback_error:
            # Redis 장애로 롤백 자체가 실패해도 원래 예외를 우선 처리
            logger.warning(
                "이메일 발송 롤백 실패 — Rate Limit/스토리지 키가 TTL 만료 전까지 잔존할 수 있음: "
                "email=%s, rollback_error=%s",
                email,
                rollback_error,
            )

        # 커스텀 비즈니스 예외는 그대로 re-raise (전역 핸들러가 적절한 상태코드로 처리)
        if isinstance(e, AppBaseException):
            raise e

        # 예측하지 못한 시스템/브로커 에러는 500으로 감싸 일관된 응답 포맷 보장
        raise InternalServerErrorException(
            detail="이메일 발송 대기열(Queue) 등록에 실패했습니다. 잠시 후 다시 시도해 주세요."
        )


async def verify_email_code(
    redis: Redis, email: str, code: str, client_ip: str | None = None
) -> None:
    """
    Input:
        - redis (Redis): 비동기 레디스 클라이언트
        - email (str): 인증을 요청한 이메일 주소
        - code (str): 사용자가 입력한 6자리 인증 코드

    Output:
        - None: 인증 성공 시 반환값 없음

    Exception:
        - VerificationCodeNotFoundException(404): 인증 코드가 존재하지 않거나 만료된 경우
        - InvalidVerificationCodeException(400): 인증 코드가 일치하지 않는 경우

    Description:
        - Redis에서 이메일에 해당하는 인증 코드를 조회하여 일치 여부를 검증합니다.
        - 인증 성공 시 기존 코드 키를 삭제하고 인증 완료 키(auth:email_verified)를 원자적으로 적재합니다.
    """
    failure_scope = "email_verify"
    await _ensure_verification_rate_limit_allowed(
        redis, failure_scope, email, client_ip
    )

    verify_key = f"auth:email_verify:{email}"
    saved_code = await redis.get(verify_key)

    # 코드가 존재하지 않거나 만료된 경우
    if not saved_code:
        await _record_verification_failure(redis, failure_scope, email, client_ip)
        raise VerificationCodeNotFoundException()

    # 코드가 일치하지 않는 경우
    if isinstance(saved_code, bytes):
        saved_code = saved_code.decode("utf-8")
    if saved_code != code:
        await _record_verification_failure(redis, failure_scope, email, client_ip)
        raise InvalidVerificationCodeException()

    # 인증 성공 시 기존 키 삭제 및 인증 완료 키 적재
    verified_key = f"auth:email_verified:{email}"

    async with redis.pipeline(transaction=True) as pipe:
        pipe.delete(verify_key)
        pipe.delete(_verification_failure_key(failure_scope, email, client_ip))
        pipe.set(verified_key, "1", ex=SIGNUP_VERIFY_TTL)
        await pipe.execute()


ADJECTIVES = [
    "포근한",
    "용감한",
    "부지런한",
    "지혜로운",
    "노래하는",
    "행복한",
    "단정한",
]
BIRDS = [
    "직박구리",
    "오목눈이",
    "참새",
    "딱새",
    "동박새",
    "제비",
    "파랑새",
]


async def generate_random_nickname(db: AsyncSession) -> str:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
    Output:
        str: 데이터베이스 중복 검사를 통과한 고유한 닉네임 문자열 (예: 포근한 오목눈이 123)
    Exception:
        None: 예외 발생 없음
    Description:
        형용사, 새 이름, 4자리 난수를 조합하여 닉네임을 생성합니다.
        DB 조회를 통해 중복 여부를 최대 5회 확인하며, 희박한 확률로 모두 중복될 경우 안전한 난수 기반 Fallback 닉네임을 반환합니다.
    """
    max_retries = 5
    for _ in range(max_retries):
        # 생성 예시: "용감한 직박구리 4567", "지혜로운 참새 7890"
        nickname = f"{secrets.choice(ADJECTIVES)} {secrets.choice(BIRDS)} {secrets.randbelow(9000) + 1000}"

        # DB 중복 검증
        stmt = select(User.id).where(User.nickname == nickname)
        result = await db.execute(stmt)
        if not result.scalar_one_or_none():
            return nickname

    # 생성 예시: "아기새1a2b3c"
    return f"아기새{secrets.token_hex(3)}"


def _calculate_age(birth: date) -> int:
    """
    Input:
        - birth (date): 사용자 생년월일

    Output:
        - int: 만 나이

    Exception: 없음

    Description:
        - 오늘 날짜 기준으로 생년월일을 비교해 만 나이를 계산합니다.
        - 생일이 아직 지나지 않은 경우 1을 빼서 정확한 만 나이를 반환합니다.
    """
    today = date.today()
    return (
        today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    )


async def process_signup(
    db: AsyncSession, redis: Redis, payload: SignUpRequest
) -> tuple[str, str, bool]:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - redis (Redis): 비동기 레디스 클라이언트
        - payload (SignUpRequest): 회원가입 요청 데이터 (이메일, 비밀번호, 닉네임, 생년월일)

    Output:
        - tuple[str, str, bool]: (액세스 토큰, 리프레시 토큰, Nest 존재 여부)

    Exception:
        - UnderAgeSignupException(400): 만 14세 미만인 경우
        - EmailNotVerifiedException(401): 이메일 인증이 완료되지 않은 경우
        - EmailAlreadyExistsException(400): 이미 가입된 이메일인 경우
        - NicknameAlreadyExistsException(400): 이미 사용 중인 닉네임인 경우

    Description:
        - 나이·이메일 인증 완료 여부·이메일·닉네임 중복을 순서대로 검증한 뒤 유저를 DB에 저장합니다.
        - 가입 성공 후 Redis의 이메일 인증 완료 키를 즉시 파기하여 재사용을 방지합니다.
        - 소셜 로그인과 동일하게 가입 즉시 토큰을 발급하여 자동 로그인을 처리합니다.
    """
    # 만 14세 미만인 경우
    if _calculate_age(payload.birth) < 14:
        raise UnderAgeSignupException()

    # Redis 이메일 인증 완료 여부 검증
    verified_key = f"auth:email_verified:{payload.email}"
    is_verified = await redis.get(verified_key)
    if not is_verified:
        raise EmailNotVerifiedException()

    # DB 이메일 및 닉네임 중복 검증
    stmt = select(User).where(
        (User.email == payload.email) | (User.nickname == payload.nickname)
    )
    result = await db.execute(stmt)
    existing_users = result.scalars().all()

    for user in existing_users:
        if user.email == payload.email:
            raise EmailAlreadyExistsException()
        if user.nickname == payload.nickname:
            raise NicknameAlreadyExistsException()

    # 비밀번호 해싱
    hashed_password = get_password_hash(payload.password)

    # DB 저장
    new_user = User(
        email=payload.email,
        password=hashed_password,
        nickname=payload.nickname,
        provider=ProviderEnum.LOCAL,
        terms_agreed=payload.terms_agreed,
        privacy_agreed=payload.privacy_agreed,
        marketing_agreed=payload.marketing_agreed,
    )

    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    # 가입 성공 시 재사용 방지를 위해 인증 완료 키 즉시 파기
    # Redis 장애 시에도 계정 생성은 성공으로 처리 (인증 완료 마커는 TTL 만료 시 자동 파기)
    try:
        await redis.delete(verified_key)
    except Exception as e:
        logger.warning(
            "회원가입 성공 후 이메일 인증 완료 키 삭제 실패 (TTL 만료 시 자동 파기): "
            "key=%s, error=%s",
            verified_key,
            e,
        )

    # 소셜 로그인과 동일하게 가입 즉시 토큰 발급 (자동 로그인)
    user_id = str(new_user.id)
    access_token = create_access_token({"sub": user_id})
    refresh_token = create_refresh_token({"sub": user_id})

    await redis.set(
        f"auth:refresh_token:{user_id}", refresh_token, ex=REFRESH_TOKEN_TTL
    )

    return access_token, refresh_token, False


async def process_login(
    db: AsyncSession, redis: Redis, payload: LoginRequest, client_ip: str | None = None
) -> tuple[str, str, bool]:
    """
    로컬 로그인 전용

    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - redis (Redis): 비동기 레디스 클라이언트
        - payload (LoginRequest): 로그인 요청 데이터 (이메일, 비밀번호)
        - client_ip (str | None): 로그인 시도 출처 IP

    Output:
        - tuple[str, str, bool]: (access_token, refresh_token, has_nest)

    Exception:
        - InvalidCredentialsException(401): 이메일이 존재하지 않거나 비밀번호가 불일치한 경우
        - SocialLoginAttemptException(400): 소셜 로그인 계정으로 로컬 로그인을 시도한 경우

    Description:
        - 이메일/비밀번호 검증 후 JWT 액세스 토큰과 리프레시 토큰을 발급합니다.
        - 발급한 리프레시 토큰을 Redis 화이트리스트(auth:refresh_token:{user_id})에 저장합니다.
        - Nest 존재 여부를 반환하며, 라우팅은 프론트엔드가 결정합니다.
        - IP와 이메일 조합별 실패 횟수를 제한해 brute force 시도를 완화합니다.
    """
    await _ensure_login_rate_limit_allowed(redis, payload.email, client_ip)

    # 유저 조회
    stmt = select(User).where(User.email == payload.email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    # 이메일 없음
    if not user:
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        await _record_login_failure(redis, payload.email, client_ip)
        raise InvalidCredentialsException()

    # 탈퇴한 계정 (defense-in-depth: 정상 탈퇴 계정은 email=None으로 위에서 이미 차단됨)
    if user.deleted_at is not None:
        await _record_login_failure(redis, payload.email, client_ip)
        raise AlreadyWithdrawnException()

    # 소셜 로그인 계정 로컬 로그인 시도
    if user.provider != ProviderEnum.LOCAL:
        await _record_login_failure(redis, payload.email, client_ip)
        raise SocialLoginAttemptException()

    # 비밀번호 불일치
    if not verify_password(payload.password, user.password):
        await _record_login_failure(redis, payload.email, client_ip)
        raise InvalidCredentialsException()

    # Nest 존재 여부 확인
    nest_stmt = select(Nest.id).where(Nest.user_id == user.id).limit(1)
    nest_result = await db.execute(nest_stmt)
    has_nest = nest_result.scalar_one_or_none() is not None

    # 토큰 발급
    user_id = str(user.id)
    access_token = create_access_token({"sub": user_id})
    refresh_token = create_refresh_token({"sub": user_id})

    # 리프레시 토큰 Redis 화이트리스트 저장 (기존 토큰 덮어쓰기)
    await redis.set(
        f"auth:refresh_token:{user_id}", refresh_token, ex=REFRESH_TOKEN_TTL
    )
    await _clear_login_failures(redis, payload.email, client_ip)

    return access_token, refresh_token, has_nest


async def _register_or_login_social_user(
    db: AsyncSession,
    redis: Redis,
    email: str | None,
    social_id: str | None,
    nickname: str | None,
    profile_url: str | None,
    provider: ProviderEnum,
    terms_agreed: bool = False,
    privacy_agreed: bool = False,
    marketing_agreed: bool = False,
) -> tuple[str, str, bool, bool]:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        redis (Redis): 레디스 클라이언트
        email (str | None): 소셜 토큰에서 추출한 이메일
        social_id (str | None): 소셜 고유 식별자 (sub)
        nickname (str | None): 추출한 닉네임 (없을 시 None)
        profile_url (str | None): 추출한 프로필 이미지 URL (없을 시 None)
        provider (ProviderEnum): 소셜 로그인 제공자
        terms_agreed (bool): 서비스 이용약관 동의 여부 (신규 가입 시 저장, 기본 False)
        privacy_agreed (bool): 개인정보 수집 및 이용 동의 여부 (신규 가입 시 저장, 기본 False)
        marketing_agreed (bool): 마케팅 정보 수신 동의 여부 (신규 가입 시 저장, 기본 False)
    Output:
        tuple[str, str, bool, bool]: 액세스 토큰, 리프레시 토큰, has_nest, is_new_user
    Exception:
        OAuthPermissionDeniedException(400): 필수 식별자(이메일, social_id) 누락 시
        LocalAccountAlreadyExistsException(400): 일반 계정과 이메일 충돌 시
    Description:
        - 구글/카카오 검증 함수로부터 전달받은 정보를 바탕으로 DB를 갱신하거나 신규 가입을 처리합니다.
        - 공통된 JWT 발급 및 Redis 세션 관리를 수행합니다.
        - Nest 존재 여부와 신규 가입 여부를 반환하며, 라우팅은 프론트엔드가 결정합니다.
    """
    if not email or not social_id:
        raise OAuthPermissionDeniedException()

    stmt = select(User).where(User.email == email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if user:
        # 탈퇴한 계정 (defense-in-depth: 정상 탈퇴 계정은 email=None으로 위 email 조회에서 이미 차단됨)
        if user.deleted_at is not None:
            raise AlreadyWithdrawnException()

        if user.provider == ProviderEnum.LOCAL:
            raise LocalAccountAlreadyExistsException()

        is_new_user = False
    else:
        # 신규 가입은 약관 동의 필수
        if not terms_agreed or not privacy_agreed:
            raise OAuthPermissionDeniedException()

        # 닉네임이 없을 경우 랜덤 닉네임 생성기로 폴백
        if not nickname:
            nickname = await generate_random_nickname(db=db)

        user = User(
            email=email,
            password=None,
            nickname=nickname,
            provider=provider,
            social_id=social_id,
            profile_url=profile_url,
            terms_agreed=terms_agreed,
            privacy_agreed=privacy_agreed,
            marketing_agreed=marketing_agreed,
        )
        db.add(user)

        try:
            await db.commit()
            await db.refresh(user)
            is_new_user = True
        except IntegrityError:
            await db.rollback()
            # 동시 요청에 의한 가입 레이스 컨디션 방어
            stmt = select(User).where(User.email == email)
            result = await db.execute(stmt)
            user = result.scalar_one()
            is_new_user = False

    # Nest(집 주소) 등록 여부 확인
    nest_stmt = select(Nest.id).where(Nest.user_id == user.id).limit(1)
    nest_result = await db.execute(nest_stmt)
    has_nest = nest_result.scalar_one_or_none() is not None

    # 둥지 자체 세션(JWT) 발급
    user_id = str(user.id)
    access_token = create_access_token({"sub": user_id})
    refresh_token = create_refresh_token({"sub": user_id})

    # Redis 리프레시 토큰 화이트리스트 등록
    await redis.set(
        f"auth:refresh_token:{user_id}", refresh_token, ex=REFRESH_TOKEN_TTL
    )

    return access_token, refresh_token, has_nest, is_new_user


async def process_google_login(
    db: AsyncSession, redis: Redis, payload: SocialLoginRequest
) -> tuple[str, str, bool, bool]:
    """
    Google 로그인 전용

    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - redis (Redis): 비동기 레디스 클라이언트
        - payload (SocialLoginRequest): 프론트엔드에서 전달받은 소셜 ID 토큰

    Output:
        - tuple[str, str, bool, bool]: (access_token, refresh_token, has_nest, is_new_user)

    Exception:
        - OAuthSessionExpiredException(401): 토큰이 만료되었거나 유효하지 않은 경우
        - OAuthPermissionDeniedException(400): 이메일 정보가 없는 경우

    Description:
        - 구글 클라이언트 ID를 사용하여 ID 토큰의 서명과 만료 여부를 검증합니다.
        - 페이로드에서 이메일, 이름(name), 프로필 사진(picture)을 추출해 공통 함수로 넘깁니다.
    """
    try:
        # Google ID Token 서명 및 만료 시간 검증
        client_id = get_settings().GOOGLE_CLIENT_ID
        idinfo = id_token.verify_oauth2_token(
            payload.id_token, requests.Request(), client_id
        )
    except ValueError:
        # 서명 검증 실패, 만료 등
        raise OAuthSessionExpiredException()

    token_nonce = idinfo.get("nonce")
    if (
        not isinstance(payload.nonce, str)
        or not isinstance(token_nonce, str)
        or not hmac.compare_digest(token_nonce, payload.nonce)
    ):
        raise OAuthSessionExpiredException()

    # 이메일 미인증 계정 차단 (Account Takeover 방지)
    email_verified = idinfo.get("email_verified", False)
    if not email_verified:
        raise OAuthPermissionDeniedException()

    return await _register_or_login_social_user(
        db=db,
        redis=redis,
        email=idinfo.get("email"),
        social_id=idinfo.get("sub"),
        nickname=idinfo.get("name"),
        profile_url=idinfo.get("picture"),
        provider=ProviderEnum.GOOGLE,
        terms_agreed=payload.terms_agreed,
        privacy_agreed=payload.privacy_agreed,
        marketing_agreed=payload.marketing_agreed,
    )


async def process_kakao_login(
    db: AsyncSession, redis: Redis, payload: SocialLoginRequest
) -> tuple[str, str, bool, bool]:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        redis (Redis): 레디스 클라이언트
        payload (SocialLoginRequest): 프론트엔드에서 전달받은 카카오 ID 토큰(OIDC)
    Output:
        tuple[str, str, bool, bool]: (access_token, refresh_token, has_nest, is_new_user)
    Exception:
        OAuthSessionExpiredException: 카카오 JWKS를 통한 서명 검증 실패 시
    Description:
        - 카카오 공개키(JWKS)를 조회하여 ID 토큰의 RS256 서명을 직접 검증합니다.
        - 페이로드에서 이메일, 닉네임(nickname), 프로필 사진(picture)을 추출해 공통 함수로 넘깁니다.
    """
    kakao_id_token = payload.id_token
    if not kakao_id_token:
        kakao_id_token = await _exchange_kakao_code_for_id_token(payload)

    kakao_jwks_client = PyJWKClient(KAKAO_JWKS_URL)

    try:
        signing_key = kakao_jwks_client.get_signing_key_from_jwt(kakao_id_token)

        idinfo = jwt.decode(
            kakao_id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=get_settings().KAKAO_CLIENT_ID,
            issuer="https://kauth.kakao.com",
        )
    except jwt.PyJWTError:
        raise OAuthSessionExpiredException()

    token_nonce = idinfo.get("nonce")
    if (
        not isinstance(payload.nonce, str)
        or not isinstance(token_nonce, str)
        or not hmac.compare_digest(token_nonce, payload.nonce)
    ):
        raise OAuthSessionExpiredException()

    return await _register_or_login_social_user(
        db=db,
        redis=redis,
        email=idinfo.get("email"),
        social_id=idinfo.get("sub"),
        nickname=idinfo.get("nickname"),
        profile_url=idinfo.get("picture"),
        provider=ProviderEnum.KAKAO,
        terms_agreed=payload.terms_agreed,
        privacy_agreed=payload.privacy_agreed,
        marketing_agreed=payload.marketing_agreed,
    )


async def process_naver_login(
    db: AsyncSession, redis: Redis, payload: SocialLoginRequest
) -> tuple[str, str, bool, bool]:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        redis (Redis): 레디스 클라이언트
        payload (SocialLoginRequest): 프론트엔드에서 전달받은 네이버 인가 코드
    Output:
        tuple[str, str, bool, bool]: (access_token, refresh_token, has_nest, is_new_user)
    Exception:
        OAuthPermissionDeniedException: payload에 code가 누락된 경우
        OAuthSessionExpiredException: 네이버 토큰 교환 또는 프로필 API 호출 실패 시
    Description:
        서버 사이드에서 code → access_token 교환 후 네이버 프로필 API를 호출하여 로그인 처리합니다.
        네이버 토큰 엔드포인트는 CORS를 허용하지 않으므로 토큰 교환은 반드시 백엔드에서 처리합니다.
    """
    if not payload.code:
        raise OAuthPermissionDeniedException()

    settings = get_settings()

    # 1단계: 인가 코드 → access_token 교환
    async with httpx.AsyncClient(follow_redirects=True) as client:
        token_response = await client.get(
            "https://nid.naver.com/oauth2.0/token",
            params={
                "grant_type": "authorization_code",
                "client_id": settings.NAVER_CLIENT_ID,
                "client_secret": settings.NAVER_CLIENT_SECRET,
                "code": payload.code,
                "state": payload.state,
                "redirect_uri": payload.redirect_uri,
            },
        )

    if token_response.status_code != 200:
        raise OAuthSessionExpiredException()

    token_data = token_response.json()
    naver_access_token = token_data.get("access_token")
    if not naver_access_token:
        raise OAuthSessionExpiredException()

    # 2단계: access_token → 유저 정보 조회
    async with httpx.AsyncClient() as client:
        profile_response = await client.get(
            "https://openapi.naver.com/v1/nid/me",
            headers={"Authorization": f"Bearer {naver_access_token}"},
        )

    if profile_response.status_code != 200:
        raise OAuthSessionExpiredException()

    user_info = profile_response.json().get("response", {})

    return await _register_or_login_social_user(
        db=db,
        redis=redis,
        email=user_info.get("email"),
        social_id=user_info.get("id"),
        nickname=user_info.get("nickname"),
        profile_url=user_info.get("profile_image"),
        provider=ProviderEnum.NAVER,
        terms_agreed=payload.terms_agreed,
        privacy_agreed=payload.privacy_agreed,
        marketing_agreed=payload.marketing_agreed,
    )


async def reissue_access_token(redis: Redis, refresh_token: str) -> tuple[str, str]:
    """
    Input:
        - redis (Redis): 비동기 레디스 클라이언트
        - refresh_token (str): 클라이언트가 전달한 JWT 리프레시 토큰

    Output:
        - tuple[str, str]: (새로 발급된 access_token, 교체된 refresh_token)

    Exception:
        - TokenExpiredException(401): 토큰이 만료된 경우
        - InvalidTokenException(401): 토큰이 유효하지 않거나 Redis 화이트리스트에 없는 경우
        - WrongTokenTypeException(401): refresh 타입 토큰이 아닌 경우
        - InternalServerErrorException(500): Redis 장애로 Lua 스크립트 실행에 실패한 경우

    Description:
        - 리프레시 토큰의 서명·타입·Redis 화이트리스트를 모두 검증합니다.
        - 검증 통과 후 액세스 토큰과 리프레시 토큰을 모두 새로 발급(Rotation)하고
          Lua 스크립트로 화이트리스트 검증과 새 토큰 저장을 원자적으로 처리합니다.
        - Redis 장애 시 InternalServerErrorException을 발생시키며, 이 경우 발급된 토큰은 반환되지 않습니다.
    """
    token_payload = verify_token(refresh_token)

    if token_payload.get("type") != "refresh":
        raise WrongTokenTypeException()

    user_id = token_payload["sub"]
    key = f"auth:refresh_token:{user_id}"

    # 토큰 Rotation: 액세스 토큰 + 리프레시 토큰 모두 새로 발급
    new_access_token = create_access_token({"sub": user_id})
    new_refresh_token = create_refresh_token({"sub": user_id})

    try:
        # Lua 스크립트로 "기존 토큰 검증 + 새 토큰 저장"을 원자적으로 처리 (경쟁 상태 방지)
        result = await redis.eval(
            _ROTATE_TOKEN_SCRIPT,
            1,
            key,
            refresh_token,
            new_refresh_token,
            str(REFRESH_TOKEN_TTL),
        )
    except RedisError:
        raise InternalServerErrorException(
            detail="토큰 재발급 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."
        )

    if result == 0 or result == -1:
        raise InvalidTokenException()

    return new_access_token, new_refresh_token


async def verify_password_reset_token(
    redis: Redis, email: str, token: str, client_ip: str | None = None
) -> None:
    """
    Input:
        - redis (Redis): 비동기 레디스 클라이언트
        - email (str): 비밀번호를 재설정할 이메일 주소
        - token (str): 이메일로 수신한 UUID 재설정 토큰

    Output:
        - None: 검증 성공 시 반환값 없음

    Exception:
        - PasswordResetTokenNotFoundException(404): 토큰이 존재하지 않거나 만료된 경우
        - InvalidPasswordResetTokenException(401): 토큰이 저장된 값과 일치하지 않는 경우

    Description:
        - Redis에서 토큰을 조회하여 일치 여부만 확인합니다. 토큰은 삭제하지 않습니다.
        - 실제 비밀번호 변경은 reset_password_by_token에서 토큰을 원자적으로 검증·삭제합니다.
    """
    failure_scope = "password_reset_verify"
    await _ensure_verification_rate_limit_allowed(
        redis, failure_scope, email, client_ip
    )

    reset_key = f"auth:password_reset:{email}"
    saved_token = await redis.get(reset_key)

    if not saved_token:
        await _record_verification_failure(redis, failure_scope, email, client_ip)
        raise PasswordResetTokenNotFoundException()

    if isinstance(saved_token, bytes):
        saved_token = saved_token.decode("utf-8")

    if saved_token != token:
        await _record_verification_failure(redis, failure_scope, email, client_ip)
        raise InvalidPasswordResetTokenException()

    await _clear_verification_failures(redis, failure_scope, email, client_ip)


async def reset_password_by_token(
    db: AsyncSession,
    redis: Redis,
    email: str,
    token: str,
    new_password: str,
    client_ip: str | None = None,
) -> None:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - redis (Redis): 비동기 레디스 클라이언트
        - email (str): 비밀번호를 재설정할 이메일 주소
        - token (str): 이메일로 수신한 UUID 재설정 토큰
        - new_password (str): 새 비밀번호 (평문)

    Output:
        - None: 성공 시 반환값 없음

    Exception:
        - PasswordResetTokenNotFoundException(404): 토큰이 존재하지 않거나 만료된 경우
        - InvalidPasswordResetTokenException(401): 토큰이 저장된 값과 일치하지 않는 경우
        - UserNotFoundByEmailException(404): 해당 이메일로 가입된 유저가 없는 경우

    Description:
        - Lua 스크립트로 토큰 검증과 삭제를 원자적으로 처리하여 단일 사용을 보장합니다.
          (비원자적 GET → 비교 → DEL은 동시 요청 시 토큰이 두 번 사용되는 경쟁 상태 발생)
        - 토큰 불일치 시 저장된 토큰을 삭제하지 않아 정상 사용자의 재시도를 보장합니다.
        - 검증 통과 후 유저 비밀번호를 해싱하여 DB에 저장합니다.
        - 비밀번호 변경 성공 후 기존 세션(refresh token)을 무효화하여
          공격자가 이전 세션을 재사용하는 것을 방지합니다.
    """
    failure_scope = "password_reset_verify"
    await _ensure_verification_rate_limit_allowed(
        redis, failure_scope, email, client_ip
    )

    reset_key = f"auth:password_reset:{email}"

    try:
        # Lua 스크립트로 토큰 검증·삭제를 원자적으로 처리 (단일 사용 보장, 경쟁 상태 방지)
        result = await redis.eval(
            _VALIDATE_AND_DELETE_TOKEN_SCRIPT, 1, reset_key, token
        )
    except RedisError:
        raise InternalServerErrorException(
            detail="비밀번호 재설정 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."
        )

    # 토큰이 존재하지 않거나 만료된 경우
    if result == 0:
        await _record_verification_failure(redis, failure_scope, email, client_ip)
        raise PasswordResetTokenNotFoundException()

    # 토큰이 일치하지 않는 경우 (삭제하지 않아 정상 사용자의 재시도 허용)
    if result == -1:
        await _record_verification_failure(redis, failure_scope, email, client_ip)
        raise InvalidPasswordResetTokenException()

    stmt = select(User).where(User.email == email)
    db_result = await db.execute(stmt)
    user = db_result.scalar_one_or_none()

    # DB에서 유저를 조회할 수 없는 경우
    if not user:
        raise UserNotFoundByEmailException()

    user.password = get_password_hash(new_password)
    await db.commit()

    await _clear_verification_failures(redis, failure_scope, email, client_ip)

    # 비밀번호 변경 성공 후 기존 세션 무효화 (refresh token 화이트리스트 삭제)
    # Redis 장애 시에도 비밀번호 변경 자체는 성공으로 처리
    try:
        await redis.delete(f"auth:refresh_token:{user.id}")
    except Exception as e:
        logger.warning(
            "비밀번호 재설정 성공 후 기존 세션 무효화 실패 — 해당 refresh token이 만료 전까지 유효할 수 있음: "
            "user_id=%s, error=%s",
            user.id,
            e,
        )


async def process_logout(redis: Redis, user_id: str) -> None:
    """
    Input:
        - redis (Redis): 비동기 레디스 클라이언트
        - user_id (str): 로그아웃할 유저의 UUID 문자열

    Output:
        - None

    Exception:
        - 없음 (이미 로그아웃된 상태여도 정상 처리)

    Description:
        - Redis 화이트리스트에서 리프레시 토큰을 삭제하여 토큰 재발급을 차단합니다.
        - 액세스 토큰은 Stateless JWT이므로 자연 만료에 맡깁니다.
        - 키가 존재하지 않아도(이미 만료·로그아웃) 예외 없이 정상 처리합니다.
    """
    await redis.delete(f"auth:refresh_token:{user_id}")
