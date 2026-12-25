"""Redis-backed fixed-window rate limiter (works with real Redis and InMemoryRedis)."""
from fastapi import HTTPException, Request

from . import db


def rate_limit(scope: str, limit: int, window_secs: int = 60):
    async def _limiter(request: Request) -> None:
        if db.redis is None:
            return
        client_ip = request.client.host if request.client else "unknown"
        auth = request.headers.get("authorization", "")
        ident = f"tok:{auth[-16:]}" if auth.startswith("Bearer ") and len(auth) > 20 else f"ip:{client_ip}"
        key = f"rl:{scope}:{ident}"
        try:
            count = await db.redis.incr(key)
            if count == 1:
                await db.redis.expire(key, window_secs)
            if count > limit:
                raise HTTPException(
                    status_code=429,
                    detail=f"Rate limit exceeded for {scope}. Try again shortly.",
                    headers={"Retry-After": str(window_secs)},
                )
        except HTTPException:
            raise
        except Exception:
            # Never block legitimate traffic if Redis counter transiently errors
            return

    return _limiter
