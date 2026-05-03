import uuid

from fastapi import APIRouter, Body, Depends, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_cache_redis
from app.core.schemas import BaseResponse
from app.core.dependencies import get_current_user_uuid
from app.db.session import get_db
from app.domains.user.schemas import (
    MarketingConsentUpdateRequest,
    NicknameUpdateRequest,
    PasswordUpdateRequest,
    ProfileImagePresignedUrlData,
    ProfileImagePresignedUrlRequest,
    ProfileImageUpdateRequest,
    UserProfileData,
    WithdrawalRequest,
)
from app.domains.user.service import (
    delete_profile_image,
    generate_profile_image_presigned_url,
    get_user_profile,
    process_withdrawal,
    update_marketing_consent,
    update_nickname,
    update_password,
    update_profile_image,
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
            provider=user.provider,
            created_at=user.created_at,
            marketing_agreed=user.marketing_agreed,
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


@router.patch(
    "/me/password",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def update_my_password(
    payload: PasswordUpdateRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[None]:
    """
    Input:
        payload (PasswordUpdateRequest): 현재 비밀번호 및 새 비밀번호
        user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        db (AsyncSession): 데이터베이스 세션
    Output:
        BaseResponse[None]: 비밀번호 변경 성공 응답 (data 없음)
    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        UserNotFoundException(404): DB에서 유저를 찾을 수 없는 경우
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우
        SocialUserPasswordChangeException(400): 소셜 로그인 유저인 경우
        InvalidCurrentPasswordException(401): 현재 비밀번호가 일치하지 않는 경우
    Description:
        현재 비밀번호를 검증한 후 새 비밀번호로 변경합니다.
        소셜 로그인 유저는 비밀번호가 없으므로 이 API를 사용할 수 없습니다.
    """
    await update_password(
        db=db,
        user_id=user_id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return BaseResponse()


@router.post(
    "/me/profile-image/presigned-url",
    response_model=BaseResponse[ProfileImagePresignedUrlData],
    status_code=status.HTTP_200_OK,
)
async def get_profile_image_presigned_url(
    payload: ProfileImagePresignedUrlRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ProfileImagePresignedUrlData]:
    """
    Input:
        payload (ProfileImagePresignedUrlRequest): 업로드할 이미지 MIME 타입
        user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
    Output:
        BaseResponse[ProfileImagePresignedUrlData]: S3 presigned PUT URL 및 저장할 profile_url
    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        InvalidImageTypeException(400): 허용되지 않는 MIME 타입인 경우
        InternalServerErrorException(500): S3 presigned URL 생성 실패 시
    Description:
        클라이언트가 이 URL로 S3에 직접 PUT 업로드한 후,
        반환된 profile_url을 PATCH /me/profile-image로 전송하여 DB에 저장합니다.
        허용 타입: image/jpeg, image/png, image/webp
    """
    upload_url, profile_url, s3_key = generate_profile_image_presigned_url(
        user_id=user_id, content_type=payload.content_type
    )
    return BaseResponse(
        data=ProfileImagePresignedUrlData(
            upload_url=upload_url,
            profile_url=profile_url,
            s3_key=s3_key,
        )
    )


@router.patch(
    "/me/profile-image",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def update_my_profile_image(
    payload: ProfileImageUpdateRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[None]:
    """
    Input:
        payload (ProfileImageUpdateRequest): S3에 업로드된 이미지의 오브젝트 URL
        user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        db (AsyncSession): 데이터베이스 세션
    Output:
        BaseResponse[None]: 프로필 사진 변경 성공 응답 (data 없음)
    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        UserNotFoundException(404): DB에서 유저를 찾을 수 없는 경우
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우
    Description:
        S3 업로드 완료 후 클라이언트가 전달한 profile_url을 DB에 저장합니다.
    """
    await update_profile_image(
        db=db, user_id=user_id, profile_url=payload.profile_url, s3_key=payload.s3_key
    )
    return BaseResponse()


@router.patch(
    "/me/marketing-consent",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def update_my_marketing_consent(
    payload: MarketingConsentUpdateRequest,
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[None]:
    """
    Input:
        payload (MarketingConsentUpdateRequest): 변경할 마케팅 정보 수신 동의 여부
        user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        db (AsyncSession): 데이터베이스 세션
    Output:
        BaseResponse[None]: 마케팅 동의 변경 성공 응답 (data 없음)
    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        UserNotFoundException(404): DB에서 유저를 찾을 수 없는 경우
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우
    Description:
        마케팅 정보 수신 동의 여부를 변경합니다. 동의(true) 또는 철회(false) 모두 처리합니다.
    """
    await update_marketing_consent(
        db=db, user_id=user_id, marketing_agreed=payload.marketing_agreed
    )
    return BaseResponse()


@router.delete(
    "/me/profile-image",
    response_model=BaseResponse[None],
    status_code=status.HTTP_200_OK,
)
async def delete_my_profile_image(
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    db: AsyncSession = Depends(get_db),
) -> BaseResponse[None]:
    """
    Input:
        user_id (uuid.UUID): Authorization 헤더 액세스 토큰에서 추출한 유저 UUID
        db (AsyncSession): 데이터베이스 세션
    Output:
        BaseResponse[None]: 프로필 사진 삭제 성공 응답 (data 없음)
    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        InvalidTokenException(401): 토큰이 유효하지 않은 경우
        UserNotFoundException(404): DB에서 유저를 찾을 수 없는 경우
        AlreadyWithdrawnException(400): 탈퇴 처리된 계정인 경우
    Description:
        DB의 profile_url을 NULL로 초기화하고 S3 오브젝트를 best-effort로 삭제합니다.
        이미 기본 이미지 상태(profile_url이 NULL)인 경우 성공으로 반환합니다.
    """
    await delete_profile_image(db=db, user_id=user_id)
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
    redis: Redis = Depends(get_cache_redis),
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
