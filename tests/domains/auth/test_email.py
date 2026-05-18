import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import patch
from redis.asyncio import Redis

from app.domains.auth.service import _verification_failure_key


@pytest.mark.asyncio
async def test_send_email_success(client: AsyncClient, redis: Redis) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처

    Output:
        None

    Exception:
        AssertionError: 응답 코드, Mock 호출 횟수 또는 Redis 데이터가 예상과 다를 경우 발생

    Description:
        정상적인 이메일과 목적(SIGNUP)을 전달했을 때 200 OK 응답을 반환하는지 확인하고,
        모킹된 Celery 태스크의 호출 여부와 Redis 내 Rate Limit 및 인증 코드 키의 적재 상태를 통합 검증합니다.
    """
    email = "test@example.com"
    purpose = "SIGNUP"
    payload = {"email": email, "purpose": purpose}

    # Celery 태스크 모킹하여 실제 발송 로직이 실행되지 않도록 함
    with patch("app.domains.auth.service.send_email_task.delay") as mock_task:
        response = await client.post("/api/v1/auth/email/send", json=payload)

        # HTTP 응답 및 Celery Task 호출 검증
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["message"] == "OK"
        mock_task.assert_called_once()

        # Redis 상태 검증 (Rate Limit 키)
        rate_limit_key = f"auth:rate_limit:email_send:{email}"
        is_limited = await redis.get(rate_limit_key)
        assert is_limited == "1"

        # Redis 상태 검증 (인증 코드 키 및 페이로드 무결성)
        verify_key = f"auth:email_verify:{email}"
        saved_code = await redis.get(verify_key)

        assert saved_code is not None
        assert len(saved_code) == 6  # 6자리 난수로 생성되었는지 확인
        assert saved_code.isdigit()  # 숫자로만 이루어져 있는지 확인


@pytest.mark.asyncio
async def test_send_email_rate_limit(client: AsyncClient, redis: Redis) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처
    Output:
        None: 결과값 없음
    Exception:
        AssertionError: 응답 코드가 429가 아닐 경우 발생
    Description:
        - Redis에 Rate Limit 키를 강제로 세팅한 후 API를 호출하여 429 Too Many Requests 에러가 정상적으로 발생하는지 확인합니다.
    """
    email = "limit@example.com"
    # 의도적으로 Redis에 1분 제한 키 세팅
    await redis.set(f"auth:rate_limit:email_send:{email}", "1", ex=60)

    payload = {"email": email, "purpose": "SIGNUP"}
    response = await client.post("/api/v1/auth/email/send", json=payload)

    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS


@pytest.mark.asyncio
async def test_send_email_invalid_format(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
    Output:
        None: 결과값 없음
    Exception:
        AssertionError: 커스텀 422 에러 포맷이 일치하지 않을 경우 발생
    Description:
        - 잘못된 이메일 형식을 전송하여 422 Unprocessable Content 에러 및 커스텀 에러 배열 구조가 반환되는지 검증합니다.
    """
    payload = {"email": "wrong_format_email", "purpose": "SIGNUP"}
    response = await client.post("/api/v1/auth/email/send", json=payload)

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    response_data = response.json()
    assert response_data["status"] == 422
    assert "data" in response_data
    assert response_data["data"][0]["field"] == "email"


@pytest.mark.asyncio
async def test_verify_email_success(client: AsyncClient, redis: Redis) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처

    Output:
        None

    Exception:
        AssertionError: 응답 코드, verified 값 또는 Redis 상태가 예상과 다를 경우 발생

    Description:
        Redis에 인증 코드를 사전 적재한 뒤 올바른 코드로 검증 요청을 보내면
        200 OK를 반환하고, 기존 인증 코드 키가 삭제되고
        인증 완료 키(auth:email_verified)가 새로 적재되는지 통합 검증합니다.
    """
    email = "verify@example.com"
    code = "123456"
    verify_key = f"auth:email_verify:{email}"
    verified_key = f"auth:email_verified:{email}"

    # 인증 코드를 Redis에 사전 적재
    await redis.set(verify_key, code, ex=180)

    payload = {"email": email, "code": code}
    response = await client.post("/api/v1/auth/email/verify", json=payload)

    # HTTP 응답 검증
    assert response.status_code == status.HTTP_200_OK

    # 기존 인증 코드 키 삭제 확인
    remaining_code = await redis.get(verify_key)
    assert remaining_code is None

    # 인증 완료 키 적재 확인
    is_verified = await redis.get(verified_key)
    assert is_verified == "1"


@pytest.mark.asyncio
async def test_verify_email_code_not_found(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 404가 아닐 경우 발생

    Description:
        Redis에 인증 코드 키가 존재하지 않는(발송 이력 없음 또는 만료) 상태에서
        코드 검증 요청을 보내면 404 Not Found를 반환하는지 확인합니다.
    """
    payload = {"email": "notfound@example.com", "code": "000000"}
    response = await client.post("/api/v1/auth/email/verify", json=payload)

    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_verify_email_invalid_code(client: AsyncClient, redis: Redis) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트
        redis (Redis): 테스트 격리용 Redis 픽스처

    Output:
        None

    Exception:
        AssertionError: 응답 코드가 400이 아닐 경우 발생

    Description:
        Redis에 인증 코드를 사전 적재한 뒤 틀린 코드로 검증 요청을 보내면
        400 Bad Request를 반환하는지 확인합니다.
    """
    email = "wrong@example.com"
    verify_key = f"auth:email_verify:{email}"

    await redis.set(verify_key, "123456", ex=180)

    payload = {"email": email, "code": "999999"}
    response = await client.post("/api/v1/auth/email/verify", json=payload)

    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_verify_email_invalid_code_records_failure(
    client: AsyncClient, redis: Redis
) -> None:
    """
    Description:
        인증 코드가 틀리면 같은 IP+이메일 조합의 검증 실패 카운터를 증가시킵니다.
    """
    email = "wrong-record@example.com"
    await redis.set(f"auth:email_verify:{email}", "123456", ex=180)

    response = await client.post(
        "/api/v1/auth/email/verify",
        json={"email": email, "code": "999999"},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    failure_key = _verification_failure_key("email_verify", email, "127.0.0.1")
    assert await redis.get(failure_key) == "1"


@pytest.mark.asyncio
async def test_verify_email_rate_limit_blocks_when_failure_count_reached(
    client: AsyncClient, redis: Redis
) -> None:
    """
    Description:
        같은 IP+이메일 조합의 인증 실패 횟수가 제한에 도달하면 429를 반환합니다.
    """
    email = "verify-limit@example.com"
    failure_key = _verification_failure_key("email_verify", email, "127.0.0.1")
    await redis.set(failure_key, "5", ex=300)
    await redis.set(f"auth:email_verify:{email}", "123456", ex=180)

    response = await client.post(
        "/api/v1/auth/email/verify",
        json={"email": email, "code": "123456"},
    )

    assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS


@pytest.mark.asyncio
async def test_verify_email_invalid_format(client: AsyncClient) -> None:
    """
    Input:
        client (AsyncClient): 비동기 HTTP 테스트 클라이언트

    Output:
        None

    Exception:
        AssertionError: 커스텀 422 에러 포맷이 일치하지 않을 경우 발생

    Description:
        6자리 숫자 형식에 맞지 않는 코드(영문자 포함, 자릿수 불일치 등)를 전송하면
        422 Unprocessable Content 에러와 함께 code 필드에 대한 에러가 반환되는지 검증합니다.
    """
    invalid_codes = ["abcdef", "12345", "1234567", "12 456"]

    for code in invalid_codes:
        payload = {"email": "format@example.com", "code": code}
        response = await client.post("/api/v1/auth/email/verify", json=payload)

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        response_data = response.json()
        assert response_data["status"] == 422
        assert "data" in response_data
        assert response_data["data"][0]["field"] == "code"
