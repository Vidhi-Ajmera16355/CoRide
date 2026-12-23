import json

from . import db
from .config import STREAM


async def emit(event_type: str, payload: dict) -> None:
    """Publish a domain event to the Redis Stream (or handle inline in memory mode)."""
    encoded = json.dumps(payload, default=str)
    await db.redis.xadd(STREAM, {"type": event_type, "payload": encoded})
    if db.redis_mode == "memory":
        from .worker import dispatch_event

        await dispatch_event(event_type, json.loads(encoded))


async def announce(pool_id: str, body: str, event: str = "info") -> None:
    """Push a non-persisted system message into a pool's live chat channel."""
    await db.redis.publish(
        f"chat:{pool_id}",
        json.dumps({"type": "system", "event": event, "body": body}),
    )
