import time
from collections import defaultdict, deque


class RateLimiter:
    """Sliding-window per-key rate limiter supporting memory and optional Redis."""

    def __init__(self, limit: int, window_seconds: int = 60):
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._redis = None

    def set_redis(self, redis_client) -> None:
        self._redis = redis_client

    def clear(self) -> None:
        self._hits.clear()

    async def allow(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        if self.limit <= 0:
            return True, 0
        if self._redis is not None:
            bucket = int(time.time() // self.window_seconds)
            rkey = f"rl:{key}:{bucket}"
            count = await self._redis.incr(rkey)
            if count == 1:
                await self._redis.expire(rkey, self.window_seconds)
            if count > self.limit:
                return False, self.window_seconds
            return True, 0

        now = time.monotonic()
        q = self._hits[key]
        cutoff = now - self.window_seconds
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= self.limit:
            retry = max(1, int(self.window_seconds - (now - q[0])))
            return False, retry
        q.append(now)
        return True, 0
