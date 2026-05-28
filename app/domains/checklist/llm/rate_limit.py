import logging
import uuid

from redis.asyncio import Redis

from app.domains.checklist.exceptions import (
    LLMCooldownException,
    LLMUserRateLimitException,
)

logger = logging.getLogger("checklist.llm.rate_limit")

LLM_USER_RATE_LIMIT_PER_HOUR = 10
LLM_COOLDOWN_WINDOW_SECONDS = 300
LLM_COOLDOWN_MAX_REQUESTS = 3


async def consume_llm_limit(
    redis: Redis,
    *,
    user_id: uuid.UUID,
    nest_id: uuid.UUID,
    document_key: str,
) -> tuple[str, str]:
    rate_key = f"llm:rate:user:{user_id}"
    cooldown_key = f"llm:cooldown:nest:{nest_id}:{document_key}"

    current = await redis.get(rate_key)
    if current is not None and int(current) >= LLM_USER_RATE_LIMIT_PER_HOUR:
        raise LLMUserRateLimitException()

    cooldown_count = await redis.incr(cooldown_key)
    if cooldown_count == 1:
        await redis.expire(cooldown_key, LLM_COOLDOWN_WINDOW_SECONDS)
    if cooldown_count > LLM_COOLDOWN_MAX_REQUESTS:
        raise LLMCooldownException()

    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)

    return rate_key, cooldown_key


async def rollback_llm_limit(
    redis: Redis,
    *,
    rate_key: str,
    cooldown_key: str,
) -> None:
    try:
        next_rate = await redis.decr(rate_key)
        if next_rate <= 0:
            await redis.delete(rate_key)
        next_cooldown = await redis.decr(cooldown_key)
        if next_cooldown <= 0:
            await redis.delete(cooldown_key)
    except Exception:
        logger.warning(
            "Failed to rollback LLM limit keys: rate_key=%s, cooldown_key=%s",
            rate_key,
            cooldown_key,
            exc_info=True,
        )
