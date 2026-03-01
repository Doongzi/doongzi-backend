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
        None: 결과값 없음
    Exception:
        AssertionError: 응답 코드 또는 데이터가 예상과 다를 경우 발생
    Description:
        - 정상적인 이메일과 목적(SIGNUP)을 전달했을 때 200 OK 응답을 반환하는지 검증합니다.
        - Celery 태스크를 모킹하여 실제 이메일 발송을 차단합니다.
    """
    payload = {"email": "test@example.com", "purpose": "SIGNUP"}

    with patch("app.domains.auth.service.send_email_task.delay") as mock_task:
        response = await client.post("/api/v1/auth/email/send", json=payload)

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["message"] == "OK"
        mock_task.assert_called_once()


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
