from datetime import timedelta
from app.core.security import get_password_hash, verify_password, create_access_token


def test_password_hashing_and_verification():
    """비밀번호 해싱 및 검증 로직이 정상 동작하는지 테스트합니다."""
    plain_pw = "my_secret_password123!"

    # 해싱 진행
    hashed_pw = get_password_hash(plain_pw)

    # 1. 해싱된 결과가 원본과 다른지 확인
    assert hashed_pw != plain_pw
    # 2. 올바른 비밀번호로 검증 시 True를 반환하는지 확인
    assert verify_password(plain_pw, hashed_pw) is True
    # 3. 틀린 비밀번호로 검증 시 False를 반환하는지 확인
    assert verify_password("wrong_password", hashed_pw) is False


def test_create_access_token():
    """JWT 액세스 토큰 생성이 정상 동작하는지 테스트합니다."""
    user_data = {"sub": "test_user_id"}

    # 토큰 생성
    token = create_access_token(data=user_data, expires_delta=timedelta(minutes=30))

    # 1. 토큰이 비어있지 않은지 확인
    assert token is not None
    # 2. 토큰이 문자열(str) 타입인지 확인
    assert isinstance(token, str)
    # 3. 토큰의 길이가 충분히 긴지 확인
    assert len(token) > 50
