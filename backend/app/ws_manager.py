"""Real-time WebSocket hub for CoRide pool rooms: presence, typing, receipts, and pool events."""
import json
import logging
from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket

from . import db

log = logging.getLogger("coride.ws")


@dataclass(eq=False)
class _Conn:
    ws: WebSocket
    user_id: str
    full_name: str


class PoolChatHub:
    """Tracks local WebSocket connections per pool for presence and broadcasts via Redis pub/sub."""

    def __init__(self) -> None:
        self._rooms: dict[str, set[_Conn]] = {}

    def channel(self, pool_id: str) -> str:
        return f"chat:{pool_id}"

    async def publish(self, pool_id: str, payload: dict[str, Any]) -> None:
        if db.redis is None:
            return
        await db.redis.publish(self.channel(pool_id), json.dumps(payload, default=str))

    def online_users(self, pool_id: str) -> list[dict[str, str]]:
        seen: dict[str, dict[str, str]] = {}
        for c in self._rooms.get(pool_id, ()):
            if c.user_id not in seen:
                seen[c.user_id] = {"user_id": c.user_id, "full_name": c.full_name}
        return list(seen.values())

    async def register(self, pool_id: str, ws: WebSocket, user_id: str, full_name: str) -> _Conn:
        conn = _Conn(ws=ws, user_id=str(user_id), full_name=full_name)
        self._rooms.setdefault(pool_id, set()).add(conn)
        await self.broadcast_presence(pool_id)
        return conn

    async def unregister(self, pool_id: str, conn: _Conn) -> None:
        room = self._rooms.get(pool_id)
        if room:
            room.discard(conn)
            if not room:
                self._rooms.pop(pool_id, None)
        # Clear any lingering typing indicator from this user
        await self.publish(pool_id, {
            "type": "typing",
            "user_id": conn.user_id,
            "user_name": conn.full_name,
            "is_typing": False,
        })
        await self.broadcast_presence(pool_id)

    async def broadcast_presence(self, pool_id: str) -> None:
        online = self.online_users(pool_id)
        await self.publish(pool_id, {
            "type": "presence",
            "online": online,
            "count": len(online),
        })

    async def broadcast_pool_event(self, pool_id: str, event: str, data: dict[str, Any] | None = None) -> None:
        await self.publish(pool_id, {
            "type": "pool_event",
            "event": event,
            "pool_id": str(pool_id),
            "data": data or {},
        })


hub = PoolChatHub()
