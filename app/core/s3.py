"""AWS S3 클라이언트 및 파일 관련 유틸리티.

S3 오브젝트 키 규칙:
    issuance/{doc_type}/{nest_id}/{YYYYMMDD_HHmmss}.pdf

    예시:
        issuance/registry/550e8400-e29b-41d4-a716-446655440000/20260308_222556.pdf
        issuance/ledger/550e8400-e29b-41d4-a716-446655440000/20260308_222556.pdf

    - 버킷명(S3_BUCKET_NAME)이 환경(local/dev/prod)을 구분하므로 키에 환경 prefix 불필요
    - 오브젝트는 비공개(private). 클라이언트에 전달 시 pre-signed URL 생성
    - DB(File.s3_url)에는 키를 저장 (pre-signed URL은 만료되므로 저장 부적합)
"""

import logging
import uuid

import boto3
from botocore.client import BaseClient
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings

logger = logging.getLogger("s3")

PRESIGNED_URL_EXPIRY = 60 * 60  # pre-signed URL 유효 시간: 1시간 (get_object용)
PRESIGNED_UPLOAD_EXPIRY = (
    60 * 10
)  # pre-signed 업로드 URL 유효 시간: 10분 (put_object용)

# head_object가 404로 응답할 때 ClientError.response["Error"]["Code"]에 들어올 수 있는 값.
# AWS/boto3 버전에 따라 "404", "NotFound", "NoSuchKey" 셋 중 하나로 내려옴.
_NOT_FOUND_ERROR_CODES = {"404", "NotFound", "NoSuchKey"}


class S3ObjectNotFoundError(Exception):
    """S3 오브젝트가 존재하지 않을 때 발생합니다 (HeadObject 404 / NoSuchKey).

    업로드 없이 complete API를 호출한 경우처럼, 서버 오류가 아닌 클라이언트 오류로
    변환되어야 하는 상황을 구분하기 위해 일반 RuntimeError와 분리한다.
    """

    def __init__(self, s3_key: str):
        self.s3_key = s3_key
        super().__init__(f"S3 오브젝트를 찾을 수 없습니다: {s3_key}")


def _get_client() -> BaseClient:
    """
    boto3 S3 클라이언트를 생성하여 반환합니다.

    Input:
        없음

    Output:
        boto3.client: S3 클라이언트 인스턴스

    Exception:
        없음

    Description:
        - local 환경에서는 AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY를 명시적으로 주입합니다.
        - dev/prod 환경에서는 EC2 IAM Role을 사용하므로 키를 주입하지 않습니다.
    """
    settings = get_settings()

    if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
        return boto3.client(
            "s3",
            region_name=settings.AWS_REGION,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        )

    return boto3.client("s3", region_name=settings.AWS_REGION)


def build_s3_key(nest_id: uuid.UUID, doc_type: str, timestamp: str) -> str:
    """
    S3 오브젝트 키를 생성합니다.

    Input:
        nest_id (uuid.UUID): 둥지 ID
        doc_type (str): 문서 종류 ("registry" | "ledger" | "contract")
        timestamp (str): "YYYYMMDD_HHmmss" 형식 타임스탬프

    Output:
        str: S3 오브젝트 키
             예: "issuance/registry/550e8400-.../20260308_222556.pdf"

    Exception:
        없음
    """
    return f"issuance/{doc_type}/{nest_id}/{timestamp}.pdf"


def upload_file(local_path: str, s3_key: str) -> None:
    """
    로컬 파일을 S3에 업로드합니다.

    Input:
        local_path (str): 업로드할 로컬 파일 절대 경로
        s3_key (str): S3 오브젝트 키 (build_s3_key()로 생성)

    Output:
        None

    Exception:
        RuntimeError: 업로드 실패 시 발생. 원본 BotoCoreError / ClientError를 래핑합니다.

    Description:
        - 업로드 오브젝트는 private(기본값)으로 설정됩니다.
        - ContentType은 application/pdf로 고정합니다.
    """
    settings = get_settings()
    client = _get_client()

    try:
        client.upload_file(
            Filename=local_path,
            Bucket=settings.S3_BUCKET_NAME,
            Key=s3_key,
            ExtraArgs={"ContentType": "application/pdf"},
        )
        logger.info("S3 업로드 완료: s3://%s/%s", settings.S3_BUCKET_NAME, s3_key)

    except (BotoCoreError, ClientError) as e:
        logger.error("S3 업로드 실패: %s → %s", local_path, e)
        raise RuntimeError(f"S3 업로드 실패: {e}") from e


def generate_presigned_url(s3_key: str, expiry: int = PRESIGNED_URL_EXPIRY) -> str:
    """
    S3 오브젝트에 대한 pre-signed URL을 생성합니다.

    Input:
        s3_key (str): S3 오브젝트 키 (DB에 저장된 값)
        expiry (int): URL 유효 시간(초), 기본값 3600(1시간)

    Output:
        str: 서명된 임시 접근 URL

    Exception:
        RuntimeError: URL 생성 실패 시 발생.

    Description:
        - 비공개 오브젝트에 대한 임시 접근 권한을 부여합니다.
        - 생성된 URL은 expiry 이후 만료되므로 DB에 저장하지 않습니다.
        - API 응답 시 호출하여 클라이언트에 전달합니다.
    """
    settings = get_settings()
    client = _get_client()

    try:
        url = client.generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.S3_BUCKET_NAME, "Key": s3_key},
            ExpiresIn=expiry,
        )
        logger.info("pre-signed URL 생성: %s (유효 %ds)", s3_key, expiry)
        return url

    except (BotoCoreError, ClientError) as e:
        logger.error("pre-signed URL 생성 실패: %s → %s", s3_key, e)
        raise RuntimeError(f"pre-signed URL 생성 실패: {e}") from e


def delete_object(s3_key: str) -> None:
    """
    S3 오브젝트를 삭제합니다.

    Input:
        s3_key (str): 삭제할 S3 오브젝트 키

    Output:
        None

    Exception:
        RuntimeError: 삭제 실패 시 발생.

    Description:
        - DB 커밋 실패 시 이미 업로드된 S3 오브젝트를 정리하는 용도로 사용합니다. (best-effort)
    """
    settings = get_settings()
    client = _get_client()

    try:
        client.delete_object(Bucket=settings.S3_BUCKET_NAME, Key=s3_key)
        logger.info("S3 오브젝트 삭제 완료: %s", s3_key)
    except (BotoCoreError, ClientError) as e:
        logger.error("S3 오브젝트 삭제 실패: %s → %s", s3_key, e)
        raise RuntimeError(f"S3 오브젝트 삭제 실패: {e}") from e


def generate_presigned_upload_url(
    s3_key: str,
    content_type: str,
    expiry: int = PRESIGNED_UPLOAD_EXPIRY,
) -> str:
    """
    S3 오브젝트 업로드를 위한 pre-signed PUT URL을 생성합니다.

    Input:
        s3_key (str): 업로드할 S3 오브젝트 키
        content_type (str): 업로드할 파일의 MIME 타입 (예: "image/jpeg")
        expiry (int): URL 유효 시간(초), 기본값 600(10분)

    Output:
        str: 서명된 임시 업로드 URL

    Exception:
        RuntimeError: URL 생성 실패 시 발생.

    Description:
        - 클라이언트가 이 URL로 직접 S3에 PUT 요청하여 파일을 업로드합니다.
        - ContentType 조건이 서명에 포함되므로, 클라이언트는 동일한 Content-Type 헤더로
          업로드해야 합니다.
        - 생성된 URL은 expiry 이후 만료되므로 DB에 저장하지 않습니다.
    """
    settings = get_settings()
    client = _get_client()

    try:
        url = client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": settings.S3_BUCKET_NAME,
                "Key": s3_key,
                "ContentType": content_type,
            },
            ExpiresIn=expiry,
        )
        logger.info("pre-signed 업로드 URL 생성: %s (유효 %ds)", s3_key, expiry)
        return url

    except (BotoCoreError, ClientError) as e:
        logger.error("pre-signed 업로드 URL 생성 실패: %s → %s", s3_key, e)
        raise RuntimeError(f"pre-signed 업로드 URL 생성 실패: {e}") from e


def head_object(s3_key: str) -> dict:
    """
    S3 오브젝트의 메타데이터를 조회합니다.

    Input:
        s3_key (str): 조회 대상 S3 오브젝트 키

    Output:
        dict: boto3 head_object 응답 (ContentLength, ContentType 등 포함)

    Exception:
        S3ObjectNotFoundError: 오브젝트가 존재하지 않는 경우(404/NoSuchKey). 클라이언트
            오류로 변환되어야 하는 상황이므로 RuntimeError와 분리된 전용 예외를 사용한다.
        RuntimeError: 그 외 AWS 오류(권한, 네트워크 등).

    Description:
        - 수동 업로드 complete 단계에서 실제 업로드된 파일의 크기·Content-Type을
          재확인하는 용도로 사용합니다.
        - 클라이언트 선언값을 신뢰하지 않고 S3가 저장한 실제 메타데이터를 본다.
    """
    settings = get_settings()
    client = _get_client()

    try:
        return client.head_object(Bucket=settings.S3_BUCKET_NAME, Key=s3_key)
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in _NOT_FOUND_ERROR_CODES:
            raise S3ObjectNotFoundError(s3_key) from e
        logger.error("S3 head_object 실패: %s → %s", s3_key, e)
        raise RuntimeError(f"S3 head_object 실패: {e}") from e
    except BotoCoreError as e:
        logger.error("S3 head_object 실패: %s → %s", s3_key, e)
        raise RuntimeError(f"S3 head_object 실패: {e}") from e


def get_object_range(s3_key: str, num_bytes: int) -> bytes:
    """
    S3 오브젝트의 앞 num_bytes 바이트만 Range GET으로 읽어 옵니다.

    Input:
        s3_key (str): 대상 S3 오브젝트 키
        num_bytes (int): 읽어올 앞부분 바이트 수 (>=1)

    Output:
        bytes: 오브젝트의 앞 num_bytes 바이트 (실제 크기가 더 작으면 전체)

    Exception:
        RuntimeError: 오브젝트가 없거나 호출/스트림 읽기 실패 시 발생.

    Description:
        - 수동 업로드 complete 단계에서 PDF 매직바이트(`%PDF-`) 검증용.
        - 전체 파일을 다운로드하지 않고 Range 헤더로 앞부분만 전송받아 비용/지연을 최소화.
    """
    settings = get_settings()
    client = _get_client()

    try:
        response = client.get_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=s3_key,
            Range=f"bytes=0-{num_bytes - 1}",
        )
        return response["Body"].read()
    except (BotoCoreError, ClientError) as e:
        logger.error("S3 get_object (range) 실패: %s → %s", s3_key, e)
        raise RuntimeError(f"S3 get_object (range) 실패: {e}") from e


def set_content_disposition_attachment(s3_key: str, filename: str) -> None:
    """
    S3 오브젝트의 Content-Disposition 메타데이터를 attachment로 재기록합니다.

    Input:
        s3_key (str): 대상 S3 오브젝트 키
        filename (str): 다운로드 시 제안할 파일명 (예: "ledger.pdf")

    Output:
        None

    Exception:
        RuntimeError: 메타데이터 갱신 실패 시 발생.

    Description:
        - 수동 업로드된 PDF를 브라우저에서 인라인 렌더링하지 않고 항상 다운로드되도록 강제합니다.
          (악성 PDF의 브라우저 내 JS 실행 등 방어)
        - S3는 기존 오브젝트의 메타데이터만 변경할 수 없으므로 CopyObject self-copy로
          Content-Disposition·ContentType을 재작성합니다.
    """
    settings = get_settings()
    client = _get_client()

    try:
        client.copy_object(
            Bucket=settings.S3_BUCKET_NAME,
            Key=s3_key,
            CopySource={"Bucket": settings.S3_BUCKET_NAME, "Key": s3_key},
            ContentType="application/pdf",
            ContentDisposition=f'attachment; filename="{filename}"',
            MetadataDirective="REPLACE",
        )
        logger.info("Content-Disposition 재기록 완료: %s (%s)", s3_key, filename)
    except (BotoCoreError, ClientError) as e:
        logger.error("Content-Disposition 재기록 실패: %s → %s", s3_key, e)
        raise RuntimeError(f"Content-Disposition 재기록 실패: {e}") from e
