import os
from functools import lru_cache
from typing import Optional

from pydantic import PostgresDsn, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# OS 환경변수에서 현재 운영 환경을 읽어와서 .env 파일 결정
current_env = os.getenv("ENV_MODE", "local")
env_filename = f".env.{current_env}"


class Settings(BaseSettings):
    """
    애플리케이션 전역 설정을 관리하는 환경변수 클래스입니다.

    Input:
        없음 (.env 파일 또는 OS 환경변수에서 자동으로 로드)

    Output:
        없음

    Exception:
        pydantic.ValidationError: 필수 환경변수가 누락되었거나 타입이 맞지 않을 때 발생

    Description:
        - 데이터베이스, Redis, AWS S3, 외부 스크래핑(등본 발급) 정보를 관리합니다.
        - .env.example 파일에 명시된 환경변수 규격을 엄격하게 따릅니다.
    """

    # 애플리케이션 기본 정보
    APP_NAME: str = "Doongzi API"
    APP_VERSION: str = "1.0.0"

    # JWT 설정
    JWT_SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24시간
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # 소셜 로그인
    GOOGLE_CLIENT_ID: str
    KAKAO_CLIENT_ID: str
    NAVER_CLIENT_ID: str
    NAVER_CLIENT_SECRET: str

    # 이메일 발송 - SMTP 설정
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str
    SMTP_PASSWORD: str

    # [MODE] 운영 환경 구분 (local, dev, prod)
    ENV_MODE: str = current_env

    # [AWS] local 환경에서만 필요하므로 Optional 처리
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None
    AWS_REGION: str = "ap-northeast-2"

    # [Database]
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    POSTGRES_HOST: str = "db"
    POSTGRES_PORT: int = 5432

    # [AWS S3]
    S3_BUCKET_NAME: str

    # [Redis]
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    # ElastiCache(클라우드)는 TLS 필수 → rediss://, 로컬 컨테이너는 redis://
    REDIS_TLS: bool = False

    # [도로명주소 API]
    JUSO_API_KEY: str
    JUSO_DETAIL_API_KEY: str

    # [시세조회 로직 - HUG 분양이력정보(지역별)]
    KHUG_PRESALE_API_KEY: str = ""

    # [시세조회 로직 - 국토교통부 실거래가 공개 API]
    APART_MARKET_PRICE_API_KEY: str = ""
    OFFICETEL_MARKET_PRICE_API_KEY: str = ""
    ROW_HOUSE_MARKET_PRICE_API_KEY: str = ""
    DETACHED_HOUSE_MARKET_PRICE_API_KEY: str = ""

    # [시세조회 로직 - 도로명주소 좌표제공 API]
    COORD_API_KEY: str = ""

    # [등본 발급 자동화]
    IROS_PHONE_NUMBER: str
    IROS_TEMPORARY_PASSWORD: str
    PAYMENT_CODE_1: str
    PAYMENT_CODE_2: str
    PREPAYMENT_PASSWORD: str

    # [건축물대장 발급 자동화]
    BUILDING_REGISTER_SERVICE_KEY: str
    EAIS_ID: str
    EAIS_PASSWORD: str

    # [LLM - OpenAI API]
    OPENAI_API_KEY: str
    LLM_MODEL: str = "gpt-5.2-mini"

    # [CORS]
    ALL_CORS_ORIGINS: str | list[str] = []

    @field_validator("ALL_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: str | list[str]) -> list[str]:
        """
        문자열 형태의 CORS 환경변수를 파이썬 리스트로 정규화합니다.

        Input:
            v (str | list[str]): 환경변수에서 읽어온 CORS 허용 도메인 값

        Output:
            list[str]: 공백이 제거된 도메인 문자열 리스트

        Exception:
            ValueError: 유효하지 않은 형식의 데이터가 들어올 경우 발생 (Pydantic 내부 처리)

        Description:
            - 쉼표로 구분된 문자열이 들어오면 쉼표 기준으로 분리하고 양옆 공백을 제거하여 리스트로 반환합니다.
            - 이미 리스트 형태이거나 JSON 배열 형태의 문자열이라면 별도 처리 없이 그대로 반환합니다.
        """
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",") if i.strip()]

        return v

    @computed_field
    @property
    def refresh_token_expire_seconds(self) -> int:
        """
        리프레시 토큰의 만료 기간(일)을 초(Seconds) 단위로 변환하여 반환합니다.

        Input:
            없음

        Output:
            int: 초 단위로 변환된 리프레시 토큰 만료 시간

        Exception:
            없음

        Description:
            - 환경변수로 주입받은 REFRESH_TOKEN_EXPIRE_DAYS를 기반으로 계산됩니다.
            - Redis의 TTL 설정(`ex` 파라미터) 등 초 단위 시간이 필요한 로직에서 전역적으로 사용됩니다.
        """
        return self.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60

    @computed_field
    @property
    def database_url(self) -> PostgresDsn:
        """
        데이터베이스 접속을 위한 비동기 URL 문자열을 안전하게 생성합니다.

        Input:
            없음

        Output:
            PostgresDsn: 안전하게 조립 및 검증된 PostgreSQL 접속 URL 객체

        Exception:
            없음

        Description:
            - 환경변수로 주입받은 데이터베이스 접속 정보들을 조합하여 연결 주소를 반환합니다.
            - PostgresDsn.build를 활용하여 비밀번호 등에 포함된 특수문자를 자동으로 안전하게 인코딩합니다.
            - 비동기 데이터베이스 드라이버인 asyncpg를 사용하도록 scheme이 고정되어 있습니다.
        """
        return PostgresDsn.build(
            scheme="postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            path=self.POSTGRES_DB,
        )

    @computed_field
    @property
    def redis_celery_broker_url(self) -> str:
        """
        Celery 브로커용 Redis URL 문자열을 생성합니다.

        Input:
            없음

        Output:
            str: Celery 브로커 접속용 Redis URL (DB 0번 사용)

        Exception:
            없음

        Description:
            - FastAPI가 Celery 태스크를 밀어넣는 채널입니다.
            - Redis DB 0번을 브로커 전용으로 사용합니다.
            - REDIS_TLS=True이면 rediss://(TLS), False이면 redis:// 사용.
        """
        scheme = "rediss" if self.REDIS_TLS else "redis"
        return f"{scheme}://{self.REDIS_HOST}:{self.REDIS_PORT}/0"

    @computed_field
    @property
    def redis_celery_backend_url(self) -> str:
        """
        Celery 결과 저장용 Redis URL 문자열을 생성합니다.

        Input:
            없음

        Output:
            str: Celery 결과 백엔드 접속용 Redis URL (DB 1번 사용)

        Exception:
            없음

        Description:
            - Celery Worker가 태스크 실행 결과를 저장하는 채널입니다.
            - FastAPI가 task_id로 폴링하여 결과를 조회합니다.
            - 브로커(DB 0)와 분리하여 관리합니다.
            - REDIS_TLS=True이면 rediss://(TLS), False이면 redis:// 사용.
        """
        scheme = "rediss" if self.REDIS_TLS else "redis"
        return f"{scheme}://{self.REDIS_HOST}:{self.REDIS_PORT}/1"

    @computed_field
    @property
    def redis_cache_url(self) -> str:
        """
        FastAPI 캐시 및 세션용 Redis URL 문자열을 생성합니다.

        Input:
            없음

        Output:
            str: FastAPI 캐시 및 세션용 Redis URL (DB 2번 사용)

        Exception:
            없음

        Description:
            - FastAPI 애플리케이션의 캐시, Rate Limit, 이메일 인증 등 범용 세션 관리를 위한 Redis DB 2번 접속 주소를 생성합니다.
            - 환경변수의 REDIS_TLS 값에 따라 보안 연결(rediss://) 또는 일반 연결(redis://) 스킴을 동적으로 결정합니다.
        """
        scheme = "rediss" if self.REDIS_TLS else "redis"
        return f"{scheme}://{self.REDIS_HOST}:{self.REDIS_PORT}/2"

    @computed_field
    @property
    def redis_pubsub_url(self) -> str:
        """
        알림 pub/sub 전용 Redis URL 문자열을 생성합니다.

        Input:
            없음

        Output:
            str: 알림 pub/sub 전용 Redis URL (DB 3번 사용)

        Exception:
            없음

        Description:
            - 실시간 알림 SSE를 위한 Redis pub/sub 전용 DB 3번 접속 주소를 생성합니다.
            - 캐시(DB 2)와 커넥션 풀을 분리하여 알림 채널 리소스를 보장합니다.
            - REDIS_TLS=True이면 rediss://(TLS), False이면 redis:// 사용.
        """
        scheme = "rediss" if self.REDIS_TLS else "redis"
        return f"{scheme}://{self.REDIS_HOST}:{self.REDIS_PORT}/3"

    # .env 파일에서 설정을 읽어올 수 있도록 Pydantic 설정
    model_config = SettingsConfigDict(
        env_file=env_filename,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        # cloud 환경에서 Docker secrets 파일을 읽는 경로
        # 파일명이 필드명과 일치해야 함 (예: /run/secrets/POSTGRES_PASSWORD)
        # 로컬에서는 해당 디렉토리가 없으면 무시됨
        secrets_dir="/run/secrets",
    )


@lru_cache()
def get_settings() -> Settings:
    """
    애플리케이션 환경 설정 객체를 반환하는 캐싱 함수입니다.

    Input:
        없음

    Output:
        Settings: 애플리케이션 전역 환경 설정 인스턴스

    Exception:
        없음

    Description:
        - FastAPI의 Depends()를 통해 API 라우터나 서비스 로직에 환경 설정을 주입할 때 사용합니다.
        - @lru_cache가 적용되어 앱 기동 후 최초 1회만 인스턴스를 생성하며, 이후 호출 시에는 디스크 I/O 없이 메모리에 캐싱된 객체를 즉시 반환하여 성능 저하를 방지합니다.
        - 테스트 환경에서 app.dependency_overrides를 이용해 설정값을 쉽게 교체(Mocking)할 수 있는 구조를 제공합니다.
    """
    return Settings()
