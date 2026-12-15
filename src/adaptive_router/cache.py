from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from .caching import Stats
from .config import settings
from .models import RetrievalDecision


class RouteCache:
    def __init__(self):
        self.stats = Stats()  # kept apart from main.cache_stats so the JSON /v1/metrics shape does not change
        self.redis = Redis.from_url(settings.redis_url, socket_connect_timeout=.3, socket_timeout=.3) if settings.redis_url else None

    async def get(self, key: str):
        if self.redis:
            try:
                raw = await self.redis.get(key)
                self.stats.counts["route.hit" if raw else "route.miss"] += 1
                return RetrievalDecision.model_validate_json(raw) if raw else None
            except (RedisError, ValidationError):
                self.stats.counts["route.error"] += 1
        else:
            self.stats.counts["route.miss"] += 1
        return None

    async def set(self, key: str, decision: RetrievalDecision):
        if self.redis:
            try:
                await self.redis.set(key, decision.model_dump_json(), ex=settings.route_cache_ttl_seconds)
            except RedisError:
                pass
