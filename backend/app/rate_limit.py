"""Redis-backed fixed-window rate limiter (IP-keyed; never trusts unverified auth headers)."""
from fastapi import HTTPException, Request

from . import db


def rate_limit(scope: str, limit: int, window_secs: int = 60):
    async def _limiter(request: Request) -> None:
        if db.redis is None:
            return
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        client_ip = forwarded or (request.client.host if request.client else "unknown")
        key = f"rl:{scope}:ip:{client_ip}"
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
            return

    return _limiter
