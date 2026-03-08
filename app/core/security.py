from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
from app.core.config import get_settings
from app.core.exceptions import UnauthorizedException


settings = get_settings()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    사용자가 입력한 평문 비밀번호와 DB에 저장된 해시 비밀번호가 일치하는지 검증합니다.

    Input:
        plain_password (str): 사용자가 입력한 평문 비밀번호
        hashed_password (str): DB에 저장된 해시 비밀번호 문자열

    Output:
        bool: 비밀번호가 일치하면 True, 불일치하면 False

    Exception:
        None: 특별히 발생하는 예외 없음

    Description:
        사용자가 입력한 평문 비밀번호와 DB에 저장된 해시 비밀번호가 일치하는지 bcrypt 알고리즘을 사용하여 검증합니다.
    """
    return bcrypt.checkpw(
        plain_password.encode("utf-8"), hashed_password.encode("utf-8")
    )


def get_password_hash(password: str) -> str:
    """
    평문 비밀번호를 bcrypt 알고리즘으로 단방향 암호화(해싱)합니다.

    Input:
        password (str): 암호화할 평문 비밀번호

    Output:
        str: 무작위 솔트가 적용되어 해싱 처리된 비밀번호 문자열 (UTF-8)

    Exception:
        None: 특별히 발생하는 예외 없음

    Description:
        평문 비밀번호에 무작위 솔트(salt)를 부여하여 bcrypt 알고리즘으로 단방향 암호화(해싱)한 뒤, DB 저장을 위해 UTF-8 문자열로 디코딩하여 반환합니다.
    """
    # 무작위 솔트(salt)를 생성하여 비밀번호를 해싱합니다.
    salt = bcrypt.gensalt()
    hashed_bytes = bcrypt.hashpw(password.encode("utf-8"), salt)

    # DB의 VARCHAR 컬럼에 저장할 수 있도록 다시 문자열로 디코딩하여 반환합니다.
    return hashed_bytes.decode("utf-8")


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """
    사용자 정보와 만료 시간을 담은 JWT 액세스 토큰을 생성합니다.

    Input:
        data (dict): 토큰 페이로드에 담을 사용자 정보 (예: sub)
        expires_delta (timedelta | None): 토큰 만료 시간. 지정하지 않으면 설정 파일의 기본값을 사용합니다.

    Output:
        str: HS256 알고리즘 등으로 서명된 JWT(JSON Web Token) 문자열

    Exception:
        None: 특별히 발생하는 예외 없음

    Description:
        사용자 정보(payload)와 만료 시간(exp)을 포함한 JWT 액세스 토큰을 생성하고, 환경변수에 지정된 시크릿 키로 서명하여 반환합니다.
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


def create_refresh_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """
    Input:
        data (dict): 토큰 페이로드에 담을 사용자 정보 (예: sub)
        expires_delta (timedelta | None): 토큰 만료 시간. 지정하지 않으면 설정 파일의 기본값을 사용합니다.

    Output:
        str: HS256 알고리즘으로 서명된 JWT 리프레시 토큰 문자열

    Exception:
        None: 특별히 발생하는 예외 없음

    Description:
        사용자 정보(payload)와 만료 시간(exp), type 클레임("refresh")을 포함한 JWT 리프레시 토큰을 생성하고,
        환경변수에 지정된 시크릿 키로 서명하여 반환합니다.
    """
    to_encode = data.copy()

    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            days=settings.REFRESH_TOKEN_EXPIRE_DAYS
        )

    to_encode.update({"exp": expire, "type": "refresh"})

    encoded_jwt = jwt.encode(
        to_encode, settings.JWT_SECRET_KEY, algorithm=settings.ALGORITHM
    )
    return encoded_jwt


def verify_token(token: str) -> dict:
    """
    Input:
        token (str): 검증할 JWT 토큰 문자열

    Output:
        dict: 디코딩된 토큰 페이로드

    Exception:
        UnauthorizedException(401): 토큰이 만료된 경우
        UnauthorizedException(401): 토큰이 유효하지 않은 경우

    Description:
        JWT 토큰을 디코딩하여 페이로드를 반환합니다.
        만료된 토큰이면 "토큰이 만료되었습니다.", 그 외 JWT 오류면 "유효하지 않은 토큰입니다." 예외를 발생시킵니다.
    """

    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.ALGORITHM]
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise UnauthorizedException("토큰이 만료되었습니다.")
    except jwt.PyJWTError:
        raise UnauthorizedException("유효하지 않은 토큰입니다.")
