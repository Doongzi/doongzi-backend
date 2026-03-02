import pytest
from httpx import AsyncClient
from fastapi import status
from unittest.mock import patch
from redis.asyncio import Redis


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
