import os
from typing import Optional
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

    # [도로명주소 API]
    JUSO_API_KEY: str

    # [등본 발급 자동화]
    IROS_PHONE_NUMBER: str
    IROS_TEMPORARY_PASSWORD: str
    PAYMENT_CODE_1: str
    PAYMENT_CODE_2: str
    PREPAYMENT_PASSWORD: str

    # [건축물대장 발급 자동화]
    BUILDING_REGISTER_SERVICE_KEY: str

    @property
    def database_url(self) -> str:
        """
        데이터베이스 연결을 위한 비동기(asyncpg) URL 문자열을 생성합니다.

        Input:
            없음

        Output:
            str: SQLAlchemy 비동기 접속용 URL 반환

        Exception:
            없음

        Description:
            - 환경변수로 주입받은 POSTGRES_* 접속 정보들을 조합하여 DSN을 반환합니다.
        """
        return f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

    # .env 파일에서 설정을 읽어올 수 있도록 Pydantic 설정
    model_config = SettingsConfigDict(
        env_file=env_filename,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


# 전역에서 settings 객체를 import 해서 사용할 수 있도록 인스턴스 생성
settings = Settings()
