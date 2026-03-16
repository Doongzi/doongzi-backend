"""공통 Pydantic field_validator 함수 모음."""


def validate_nickname(v: str) -> str:
    """
    Input:
        v (str): 사용자가 입력한 닉네임

    Output:
        str: 앞뒤 공백이 제거된 유효한 닉네임

    Exception:
        ValueError: 공백만으로 구성되거나 2~20자 범위를 벗어난 경우 발생

    Description:
        - 앞뒤 공백을 제거한 후 길이를 검증합니다.
        - 공백만으로 구성된 닉네임은 허용하지 않습니다.
    """
    stripped = v.strip()
    if not stripped:
        raise ValueError("닉네임은 공백만으로 구성할 수 없습니다.")
    if not (2 <= len(stripped) <= 20):
        raise ValueError("닉네임은 2자 이상 20자 이하여야 합니다.")
    return stripped


def validate_password(v: str) -> str:
    """
    Input:
        v (str): 사용자가 입력한 비밀번호

    Output:
        str: 유효성 검증을 통과한 비밀번호

    Exception:
        ValueError: 영문(ASCII), 숫자, 특수문자 중 하나라도 없거나 공백이 포함된 경우 발생

    Description:
        - 10자 이상, 영문(ASCII)/숫자/특수문자 혼합, 공백 불가
        - Pydantic v2의 pydantic-core는 Rust regex 크레이트를 사용하여 lookahead를 지원하지 않으므로
          조건을 직접 검증합니다.
        - 한글 등 비ASCII 문자는 영문으로 인정하지 않습니다.
        - 공백은 특수문자로 인정하지 않으며, 비밀번호 내 포함 자체를 금지합니다.
    """
    has_letter = any(c.isascii() and c.isalpha() for c in v)
    has_digit = any(c.isdigit() for c in v)
    has_special = any(not c.isalnum() and not c.isspace() for c in v)
    has_no_space = not any(c.isspace() for c in v)
    if not has_letter or not has_digit or not has_special or not has_no_space:
        raise ValueError(
            "비밀번호는 영문, 숫자, 특수문자를 모두 포함해야 하며 공백은 허용되지 않습니다."
        )
    return v
