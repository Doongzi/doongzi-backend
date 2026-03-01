from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
from app.core.config import get_settings

settings = get_settings()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    사용자가 입력한 평문 비밀번호와 DB에 저장된 해시 비밀번호가 일치하는지 검증합니다.

    Args:
        plain_password (str): 사용자가 입력한 평문 비밀번호
        hashed_password (str): DB에 저장되어 있는 해시된 비밀번호

    Returns:
        bool: 비밀번호가 일치하면 True, 그렇지 않으면 False
    """
    return bcrypt.checkpw(
        plain_password.encode("utf-8"), hashed_password.encode("utf-8")
    )


def get_password_hash(password: str) -> str:
    """
    평문 비밀번호를 bcrypt 알고리즘으로 단방향 암호화(해싱)합니다.

    Args:
        password (str): 해싱할 평문 비밀번호

    Returns:
        str: 해싱이 완료된 암호화 문자열
    """
    # 무작위 솔트(salt)를 생성하여 비밀번호를 해싱합니다.
    salt = bcrypt.gensalt()
    hashed_bytes = bcrypt.hashpw(password.encode("utf-8"), salt)

    # DB의 VARCHAR 컬럼에 저장할 수 있도록 다시 문자열로 디코딩하여 반환합니다.
    return hashed_bytes.decode("utf-8")


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """
    사용자 정보와 만료 시간을 담은 JWT 액세스 토큰을 생성합니다.

    Args:
        data (dict): 토큰 페이로드에 담을 데이터 (예: {"sub": "user_id"})
        expires_delta (timedelta | None, optional): 토큰 유효 기간. 지정하지 않으면 기본값을 사용합니다.

    Returns:
        str: 서명된 JWT 문자열
    """
    to_encode = data.copy()

    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )

    to_encode.update({"exp": expire})

    encoded_jwt = jwt.encode(
        to_encode, settings.JWT_SECRET_KEY, algorithm=settings.ALGORITHM
    )
    return encoded_jwt
