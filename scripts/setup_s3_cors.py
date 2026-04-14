"""S3 버킷 CORS 설정 스크립트.

수동 업로드(Manual Upload) 기능에서 FE가 브라우저에서 S3에 직접 PUT 하려면
버킷에 PUT 메서드와 FE origin을 허용하는 CORS 규칙이 필요하다.

ENV_MODE 별로 `S3_BUCKET_NAME`과 `ALL_CORS_ORIGINS`가 이미 분기돼 있으므로
현재 환경의 settings를 그대로 읽어서 해당 버킷에만 규칙을 덮어쓴다.

사용법:
    uv run python scripts/setup_s3_cors.py            # 현재 ENV_MODE 기준
    ENV_MODE=dev uv run python scripts/setup_s3_cors.py
    ENV_MODE=prod uv run python scripts/setup_s3_cors.py

멱등(idempotent): 여러 번 실행해도 같은 규칙만 유지된다.
"""

import logging
import sys

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings

settings = get_settings()

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("setup_s3_cors")


def build_cors_rules(origins: list[str]) -> list[dict]:
    return [
        {
            "AllowedOrigins": origins,
            "AllowedMethods": ["PUT", "GET", "HEAD"],
            "AllowedHeaders": ["*"],
            "ExposeHeaders": ["ETag"],
            "MaxAgeSeconds": 3000,
        }
    ]


def main() -> int:
    bucket = settings.S3_BUCKET_NAME
    origins = settings.ALL_CORS_ORIGINS

    if not bucket:
        logger.error("S3_BUCKET_NAME이 설정돼있지 않습니다.")
        return 1
    if not origins:
        logger.error("ALL_CORS_ORIGINS가 비어있습니다.")
        return 1

    logger.info("대상 버킷: %s", bucket)
    logger.info("허용 origin: %s", origins)

    client = boto3.client("s3")
    try:
        client.put_bucket_cors(
            Bucket=bucket,
            CORSConfiguration={"CORSRules": build_cors_rules(list(origins))},
        )
    except (BotoCoreError, ClientError) as exc:
        logger.error("CORS 설정 실패: %s", exc)
        return 2

    current = client.get_bucket_cors(Bucket=bucket)["CORSRules"]
    logger.info("적용 완료: %s", current)
    return 0


if __name__ == "__main__":
    sys.exit(main())
