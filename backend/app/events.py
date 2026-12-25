import json
import uuid
from datetime import datetime, timezone

from . import db
from .config import STREAM
from .ws_manager import hub


async def emit(event_type: str, payload: dict) -> None:
    """Publish a domain event to the Redis Stream (or handle inline in memory mode)."""
    encoded = json.dumps(payload, default=str)
    await db.redis.xadd(STREAM, {"type": event_type, "payload": encoded})
    if db.redis_mode == "memory":
        from .worker import dispatch_event

        await dispatch_event(event_type, json.loads(encoded))


async def announce(pool_id: str, body: str, event: str = "info") -> None:
    """Persist and broadcast a system message into a pool's live chat channel."""
    pid = str(pool_id)
    mid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    if db.database is not None:
        await db.database["chat_messages"].insert_one({
            "_id": mid,
            "pool_id": pid,
            "sender_id": "system",
            "kind": "system",
            "event": event,
            "body": body,
            "created_at": now,
        })
    await hub.publish(pid, {
        "type": "system",
        "id": mid,
        "event": event,
        "body": body,
        "created_at": now.isoformat(),
    })


async def notify_pool(pool_id: str, event: str, data: dict | None = None) -> None:
    """Broadcast a lightweight state-change ping so connected clients refresh immediately."""
    await hub.broadcast_pool_event(str(pool_id), event, data)
