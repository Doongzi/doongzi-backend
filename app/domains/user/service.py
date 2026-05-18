import logging
import uuid
from datetime import datetime, timezone

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import select

from app.core.config import get_settings
from app.core.exceptions import InternalServerErrorException
from app.core.s3 import (
    S3ObjectNotFoundError,
    delete_object,
    generate_presigned_upload_url,
    get_object_range,
    head_object,
)
from app.core.security import get_password_hash, verify_password
from app.domains.user.exceptions import (
    AlreadyWithdrawnException,
    InvalidImageTypeException,
    InvalidCurrentPasswordException,
    NicknameDuplicateException,
    SocialUserPasswordChangeException,
    UserNotFoundException,
)
from app.domains.user.schemas import WithdrawalRequest
from app.models.enums import ProviderEnum
from app.models.user import User

logger = logging.getLogger("user.service")

PROFILE_IMAGE_KEY_PREFIX = "profile"
PROFILE_IMAGE_MAX_BYTES = 5 * 1024 * 1024
PROFILE_IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
PROFILE_IMAGE_MAGIC_BYTES_MAX_LENGTH = 12


async def get_user_profile(db: AsyncSession, user_id: uuid.UUID) -> User:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 조회할 유저의 UUID
    Output:
        User: 조회된 유저 ORM 객체
    Exception:
        UserNotFoundException(404): DB에 해당 user_id를 가진 유저가 존재하지 않을 경우 발생
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우 발생
    Description:
        UUID를 기반으로 DB에서 유저 정보를 단건 조회하여 반환합니다.
    """
    user = await db.get(User, user_id)

    if not user:
        raise UserNotFoundException()

    if user.deleted_at is not None:
        raise AlreadyWithdrawnException()

    return user


async def update_nickname(db: AsyncSession, user_id: uuid.UUID, nickname: str) -> None:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 변경 요청 유저의 UUID
        nickname (str): 변경할 닉네임 (Pydantic 검증 완료된 값)

    Output:
        None

    Exception:
        UserNotFoundException(404): DB에 해당 user_id를 가진 유저가 존재하지 않을 경우 발생
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우 발생
        NicknameDuplicateException(409): 이미 사용 중인 닉네임인 경우 발생

    Description:
        1. 유저 존재 및 탈퇴 여부 확인
        2. 닉네임 중복 확인 (본인 제외)
        3. DB 업데이트
    """
    user = await get_user_profile(db=db, user_id=user_id)

    duplicate = await db.scalar(
        select(User.id).where(User.nickname == nickname, User.id != user_id)
    )
    if duplicate:
        raise NicknameDuplicateException()

    user.nickname = nickname
    await db.commit()


async def update_password(
    db: AsyncSession,
    user_id: uuid.UUID,
    current_password: str,
    new_password: str,
) -> None:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 변경 요청 유저의 UUID
        current_password (str): 현재 비밀번호 (평문)
        new_password (str): 새 비밀번호 (Pydantic 검증 완료된 평문)

    Output:
        None

    Exception:
        UserNotFoundException(404): DB에 해당 user_id를 가진 유저가 존재하지 않을 경우 발생
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우 발생
        SocialUserPasswordChangeException(400): 소셜 로그인 유저인 경우 발생
        InvalidCurrentPasswordException(401): 현재 비밀번호가 일치하지 않는 경우 발생

    Description:
        1. 유저 존재 및 탈퇴 여부 확인
        2. 소셜 로그인 유저 여부 확인 (password 필드가 None)
        3. 현재 비밀번호 검증
        4. 새 비밀번호 해싱 후 DB 업데이트
    """
    user = await get_user_profile(db=db, user_id=user_id)

    if user.password is None:
        raise SocialUserPasswordChangeException()

    if not verify_password(current_password, user.password):
        raise InvalidCurrentPasswordException()

    user.password = get_password_hash(new_password)
    await db.commit()


def generate_profile_image_presigned_url(
    user_id: uuid.UUID, content_type: str
) -> tuple[str, str, str]:
    """
    Input:
        user_id (uuid.UUID): 요청 유저의 UUID (S3 키 생성에 사용)
        content_type (str): 업로드할 이미지 MIME 타입 (Pydantic 검증 완료된 값)

    Output:
        tuple[str, str, str]: (presigned PUT URL, S3 오브젝트 URL, S3 키)
            - presigned PUT URL: 클라이언트가 S3에 직접 업로드할 서명된 URL (10분 유효)
            - S3 오브젝트 URL: 업로드 완료 후 DB에 저장할 공개 접근 경로
            - S3 키: DB 커밋 실패 시 고아 오브젝트 정리에 사용

    Exception:
        InternalServerErrorException(500): S3 presigned URL 생성 실패 시 발생

    Description:
        - S3 키 규칙: profile/{user_id}/{uuid4}.{ext}
        - ContentType이 서명에 포함되므로 클라이언트는 동일한 Content-Type 헤더로 업로드해야 합니다.
    """
    ext = content_type.split("/")[1]  # "image/jpeg" → "jpeg"
    s3_key = f"profile/{user_id}/{uuid.uuid4()}.{ext}"

    settings = get_settings()
    try:
        upload_url = generate_presigned_upload_url(
            s3_key=s3_key, content_type=content_type
        )
    except RuntimeError as e:
        logger.error("프로필 이미지 presigned URL 생성 실패: %s", e)
        raise InternalServerErrorException()
    profile_url = f"https://{settings.S3_BUCKET_NAME}.s3.{settings.AWS_REGION}.amazonaws.com/{s3_key}"

    return upload_url, profile_url, s3_key


def _build_profile_image_url(s3_key: str) -> str:
    settings = get_settings()
    return (
        f"https://{settings.S3_BUCKET_NAME}.s3."
        f"{settings.AWS_REGION}.amazonaws.com/{s3_key}"
    )


def _verify_profile_image_s3_key(s3_key: str, user_id: uuid.UUID) -> None:
    expected_prefix = f"{PROFILE_IMAGE_KEY_PREFIX}/{user_id}/"
    if not s3_key.startswith(expected_prefix):
        raise InvalidImageTypeException("유효하지 않은 프로필 이미지 경로입니다.")

    tail = s3_key[len(expected_prefix) :]
    if "/" in tail or ".." in tail or "." not in tail:
        raise InvalidImageTypeException("유효하지 않은 프로필 이미지 경로입니다.")


def _verify_profile_image_url(profile_url: str, s3_key: str) -> None:
    if profile_url != _build_profile_image_url(s3_key):
        raise InvalidImageTypeException("유효하지 않은 프로필 이미지 URL입니다.")


def _is_valid_profile_image_magic(content_type: str, head_bytes: bytes) -> bool:
    if content_type == "image/jpeg":
        return head_bytes.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return head_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return (
            len(head_bytes) >= 12
            and head_bytes[:4] == b"RIFF"
            and head_bytes[8:12] == b"WEBP"
        )
    return False


def _verify_uploaded_profile_image_object(s3_key: str) -> None:
    try:
        meta = head_object(s3_key)
    except S3ObjectNotFoundError as e:
        raise InvalidImageTypeException(
            "업로드된 프로필 이미지를 찾을 수 없습니다."
        ) from e

    size = meta.get("ContentLength", 0)
    if size > PROFILE_IMAGE_MAX_BYTES:
        raise InvalidImageTypeException("이미지 크기는 5MB 이하만 가능합니다.")

    content_type = meta.get("ContentType", "").partition(";")[0].strip().lower()
    if content_type not in PROFILE_IMAGE_CONTENT_TYPES:
        raise InvalidImageTypeException(
            "지원하지 않는 이미지 형식입니다. (image/jpeg, image/png, image/webp)"
        )

    head_bytes = get_object_range(s3_key, PROFILE_IMAGE_MAGIC_BYTES_MAX_LENGTH)
    if not _is_valid_profile_image_magic(content_type, head_bytes):
        raise InvalidImageTypeException("유효한 이미지 파일이 아닙니다.")


def _best_effort_delete_profile_image(s3_key: str, *, reason: str) -> None:
    try:
        delete_object(s3_key)
        logger.info("프로필 이미지 S3 오브젝트 정리 완료: %s (%s)", s3_key, reason)
    except RuntimeError:
        logger.warning(
            "프로필 이미지 S3 오브젝트 정리 실패 (best-effort) — s3_key=%s, reason=%s",
            s3_key,
            reason,
        )


async def update_profile_image(
    db: AsyncSession, user_id: uuid.UUID, profile_url: str, s3_key: str
) -> None:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 변경 요청 유저의 UUID
        profile_url (str): S3에 업로드된 이미지의 오브젝트 URL
        s3_key (str): 업로드된 S3 오브젝트 키 (DB 커밋 실패 시 고아 오브젝트 정리에 사용)

    Output:
        None

    Exception:
        UserNotFoundException(404): DB에 해당 user_id를 가진 유저가 존재하지 않을 경우 발생
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우 발생

    Description:
        S3 업로드 완료 후 클라이언트로부터 전달받은 profile_url을 DB에 저장합니다.
        DB 커밋 실패 시 새로 업로드된 S3 오브젝트를 best-effort로 삭제하여 고아 오브젝트를 방지합니다.
        DB 커밋 성공 후 기존 프로필 이미지가 있으면 해당 S3 오브젝트를 best-effort로 삭제합니다.
    """
    user = await get_user_profile(db=db, user_id=user_id)
    _verify_profile_image_s3_key(s3_key, user_id)
    _verify_profile_image_url(profile_url, s3_key)

    try:
        _verify_uploaded_profile_image_object(s3_key)
    except Exception:
        _best_effort_delete_profile_image(s3_key, reason="verification failed")
        raise

    # 기존 프로필 이미지 S3 키 추출 (교체 후 best-effort 삭제에 사용)
    old_s3_key: str | None = None
    if user.profile_url:
        # profile_url 형식: https://{bucket}.s3.{region}.amazonaws.com/{s3_key}
        amazonaws_marker = "amazonaws.com/"
        idx = user.profile_url.find(amazonaws_marker)
        if idx != -1:
            old_s3_key = user.profile_url[idx + len(amazonaws_marker) :]

    user.profile_url = profile_url
    try:
        await db.commit()
    except Exception:
        _best_effort_delete_profile_image(s3_key, reason="db commit failed")
        raise

    # DB 커밋 성공 후 기존 S3 오브젝트 best-effort 삭제
    if old_s3_key:
        try:
            delete_object(old_s3_key)
        except RuntimeError:
            logger.warning(
                "기존 프로필 이미지 S3 삭제 실패 (best-effort) — s3_key=%s", old_s3_key
            )


async def delete_profile_image(db: AsyncSession, user_id: uuid.UUID) -> None:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 삭제 요청 유저의 UUID

    Output:
        None

    Exception:
        UserNotFoundException(404): DB에 해당 user_id를 가진 유저가 존재하지 않을 경우 발생
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우 발생

    Description:
        DB의 profile_url을 NULL로 초기화한 뒤, 기존 S3 오브젝트를 best-effort로 삭제합니다.
        profile_url이 없는 경우(이미 기본 이미지 상태)는 아무 작업 없이 성공 반환합니다.
    """
    user = await get_user_profile(db=db, user_id=user_id)

    if not user.profile_url:
        return

    amazonaws_marker = "amazonaws.com/"
    idx = user.profile_url.find(amazonaws_marker)
    s3_key: str | None = None
    if idx != -1:
        s3_key = user.profile_url[idx + len(amazonaws_marker) :]

    user.profile_url = None
    await db.commit()

    if s3_key:
        try:
            delete_object(s3_key)
        except RuntimeError:
            logger.warning(
                "프로필 이미지 S3 삭제 실패 (best-effort) — s3_key=%s", s3_key
            )


async def update_marketing_consent(
    db: AsyncSession, user_id: uuid.UUID, marketing_agreed: bool
) -> None:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 변경 요청 유저의 UUID
        marketing_agreed (bool): 변경할 마케팅 정보 수신 동의 여부

    Output:
        None

    Exception:
        UserNotFoundException(404): DB에 해당 user_id를 가진 유저가 존재하지 않을 경우 발생
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우 발생

    Description:
        마케팅 정보 수신 동의 여부를 변경합니다.
    """
    user = await get_user_profile(db=db, user_id=user_id)
    if user.marketing_agreed == marketing_agreed:
        return
    user.marketing_agreed = marketing_agreed
    await db.commit()


async def _revoke_kakao(access_token: str) -> None:
    """
    카카오 소셜 연동을 해제합니다.

    Input:
        access_token (str): 프론트엔드로부터 전달받은 1회용 카카오 access_token

    Output:
        None

    Exception:
        httpx.HTTPError: 카카오 API 호출 실패 시 발생 (호출부에서 best-effort 처리)

    Description:
        사용자 액세스 토큰(Bearer) 방식으로 카카오 연동을 해제합니다.
        전달받은 access_token은 이 함수 스코프 내에서만 사용되고 즉시 소멸합니다.
        DB에 저장하지 않습니다.
    """
    async with httpx.AsyncClient() as client:
        await client.post(
            "https://kapi.kakao.com/v1/user/unlink",
            headers={"Authorization": f"Bearer {access_token}"},
        )


async def _revoke_naver(access_token: str) -> None:
    """
    네이버 소셜 연동을 해제합니다.

    Input:
        access_token (str): 프론트엔드로부터 전달받은 1회용 네이버 access_token

    Output:
        None

    Exception:
        httpx.HTTPError: 네이버 API 호출 실패 시 발생 (호출부에서 best-effort 처리)

    Description:
        네이버 토큰 삭제 API를 호출하여 연동을 해제합니다.
        전달받은 access_token은 이 함수 스코프 내에서만 사용되고 즉시 소멸합니다.
        DB에 저장하지 않습니다.
    """
    settings = get_settings()
    async with httpx.AsyncClient() as client:
        await client.get(
            "https://nid.naver.com/oauth2.0/token",
            params={
                "grant_type": "delete",
                "client_id": settings.NAVER_CLIENT_ID,
                "client_secret": settings.NAVER_CLIENT_SECRET,
                "access_token": access_token,
                "service_provider": "NAVER",
            },
        )


async def process_withdrawal(
    db: AsyncSession,
    redis: Redis,
    user_id: uuid.UUID,
    payload: WithdrawalRequest,
) -> None:
    """
    회원 탈퇴를 처리합니다.

    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        redis (Redis): 비동기 레디스 클라이언트
        user_id (uuid.UUID): 탈퇴 요청 유저의 UUID
        payload (WithdrawalRequest): 탈퇴 요청 데이터 (KAKAO/NAVER의 경우 social_access_token 포함)

    Output:
        None

    Exception:
        UserNotFoundException(404): 토큰은 유효하나 DB에 유저가 존재하지 않는 경우
        AlreadyWithdrawnException(400): 이미 탈퇴 처리된 계정인 경우

    Description:
        회원 탈퇴를 처리합니다. 처리 순서는 아래와 같습니다.

        1. 유저 존재 여부 확인 (404)
        2. 이미 탈퇴한 계정 여부 확인 (400)
        3. 미결제 구독 확인 (409) — Payment 모델 도입 후 활성화
        4. DB Soft Delete 트랜잭션: deleted_at 설정, email/nickname 마스킹
        5. Redis refresh_token 삭제 (즉시 로그아웃, best-effort)
        6. 소셜 OAuth Revoke (best-effort — 실패해도 탈퇴는 성공 처리)
           - KAKAO: 프론트에서 전달받은 1회용 access_token 사용 (Bearer 방식)
           - NAVER: 프론트에서 전달받은 1회용 access_token 사용
           - GOOGLE: 프론트엔드 책임 (google.accounts.id.revoke)
           - LOCAL: 해당 없음
    """
    user = await db.get(User, user_id)

    # 1. 유저 존재 여부 확인 (유효한 토큰이지만 DB에 유저가 없는 경우 — 데이터 불일치 방어)
    if user is None:
        raise UserNotFoundException()

    # 2. 이미 탈퇴한 계정 → 400
    if user.deleted_at is not None:
        raise AlreadyWithdrawnException()

    # 3. 미결제 구독 확인 → 409 (Payment 모델 도입 후 활성화)
    # if await _check_unpaid_subscription(db, user_id):
    #     raise UnpaidSubscriptionException()

    # 4. DB Soft Delete 트랜잭션 (개인정보 즉시 마스킹)
    user.deleted_at = datetime.now(timezone.utc)
    user.email = None
    user.nickname = f"탈퇴한유저#{str(user.id)[:8]}"
    await db.commit()

    # 5. Redis refresh_token 삭제 (즉시 로그아웃, best-effort — DB commit 이후이므로 실패해도 탈퇴 완료)
    try:
        await redis.delete(f"auth:refresh_token:{user_id}")
    except Exception:
        logger.warning(
            "Redis refresh_token 삭제 실패 (best-effort) — user_id=%s", user_id
        )

    # 6. 소셜 OAuth Revoke (best-effort: 실패해도 탈퇴 응답에 영향 없음)
    try:
        if user.provider == ProviderEnum.KAKAO and payload.social_access_token:
            await _revoke_kakao(payload.social_access_token)
        elif user.provider == ProviderEnum.NAVER and payload.social_access_token:
            await _revoke_naver(payload.social_access_token)
        # GOOGLE: 프론트엔드가 google.accounts.id.revoke로 처리
        # LOCAL: 소셜 연동 없음, skip
    except Exception:
        logger.warning(
            "OAuth revoke 실패 (best-effort) — provider=%s, user_id=%s",
            user.provider,
            user.id,
        )
