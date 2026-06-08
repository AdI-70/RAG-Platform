import json
import hashlib
from typing import Optional, Any
from redis.asyncio import Redis

from app.core.config import settings

_redis_client: Optional[Redis] = None


def get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


async def close_redis():
    global _redis_client
    if _redis_client:
        await _redis_client.close()


def generate_cache_key(tenant_id: str, roles: list[str], query: str, top_k: int) -> str:
    """Generate a stable cache key based on query, tenant, and roles."""
    # Sort roles to ensure stable keys
    sorted_roles = ",".join(sorted(roles))
    raw_key = f"{tenant_id}:{sorted_roles}:{top_k}:{query.strip().lower()}"
    return f"rag:query:{hashlib.sha256(raw_key.encode()).hexdigest()}"


async def get_cached_response(key: str) -> Optional[dict]:
    try:
        redis = get_redis()
        cached = await redis.get(key)
        if cached:
            return json.loads(cached)
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning(f"Redis cache GET error: {e}")
    return None


async def set_cached_response(key: str, data: dict, ttl: int = 3600):
    try:
        redis = get_redis()
        await redis.setex(key, ttl, json.dumps(data))
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning(f"Redis cache SET error: {e}")
