import asyncio
import logging
import time
from typing import Any

from urllib.parse import urlsplit

from pymongo import ASCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import ConfigurationError
from redis import asyncio as aioredis

from .config import settings

log = logging.getLogger("coride.db")

mongo_client: AsyncMongoClient | None = None
database: AsyncDatabase | None = None
redis: Any = None
redis_mode: str = "redis"  # "redis" or "memory"


class _InMemoryPubSub:
    def __init__(self, broker: "InMemoryRedis") -> None:
        self._broker = broker
        self._queue: asyncio.Queue[dict[str, str]] = asyncio.Queue()
        self._channels: set[str] = set()

    async def subscribe(self, channel: str) -> None:
        self._channels.add(channel)
        self._broker._subscribers.setdefault(channel, set()).add(self._queue)

    async def unsubscribe(self, channel: str) -> None:
        self._channels.discard(channel)
        subs = self._broker._subscribers.get(channel)
        if subs:
            subs.discard(self._queue)

    async def listen(self):
        while True:
            msg = await self._queue.get()
            yield msg

    async def aclose(self) -> None:
        for ch in list(self._channels):
            await self.unsubscribe(ch)


class InMemoryRedis:
    """Single-process fallback for local dev when Redis/Memurai is not running."""

    def __init__(self) -> None:
        self._locks: dict[str, tuple[str, float]] = {}
        self._counters: dict[str, tuple[int, float]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, str]]]] = {}
        self._stream_seq = 0

    async def ping(self) -> bool:
        return True

    async def incr(self, key: str) -> int:
        now = time.monotonic()
        val, exp = self._counters.get(key, (0, float("inf")))
        if exp <= now:
            val, exp = 0, float("inf")
        val += 1
        self._counters[key] = (val, exp)
        return val

    async def expire(self, key: str, seconds: int) -> bool:
        if key not in self._counters:
            return False
        val, _ = self._counters[key]
        self._counters[key] = (val, time.monotonic() + seconds)
        return True

    async def set(self, key: str, value: str, nx: bool = False, px: int | None = None, ex: int | None = None) -> bool:
        now = time.monotonic()
        existing = self._locks.get(key)
        if existing and existing[1] <= now:
            self._locks.pop(key, None)
            existing = None
        if nx and existing is not None:
            return False
        if px is not None:
            exp = now + (px / 1000.0)
        elif ex is not None:
            exp = now + float(ex)
        else:
            exp = float("inf")
        self._locks[key] = (value, exp)
        return True

    async def get(self, key: str) -> str | None:
        now = time.monotonic()
        existing = self._locks.get(key)
        if not existing:
            return None
        if existing[1] <= now:
            self._locks.pop(key, None)
            return None
        return existing[0]

    async def delete(self, key: str) -> int:
        return 1 if self._locks.pop(key, None) is not None else 0

    async def eval(self, lua: str, numkeys: int, key: str, token: str) -> int:
        # Matches lock_release compare-and-delete semantics.
        now = time.monotonic()
        existing = self._locks.get(key)
        if existing and existing[1] <= now:
            self._locks.pop(key, None)
            return 0
        if existing and existing[0] == token:
            self._locks.pop(key, None)
            return 1
        return 0

    async def publish(self, channel: str, message: str) -> int:
        subs = list(self._subscribers.get(channel, ()))
        for q in subs:
            await q.put({"type": "message", "channel": channel, "data": message})
        return len(subs)

    def pubsub(self) -> _InMemoryPubSub:
        return _InMemoryPubSub(self)

    async def xadd(self, stream: str, fields: dict[str, str]) -> str:
        self._stream_seq += 1
        return f"{int(time.time() * 1000)}-{self._stream_seq}"

    async def xgroup_create(self, *args, **kwargs) -> None:
        return None

    async def xreadgroup(self, *args, **kwargs):
        await asyncio.sleep(5)
        return []

    async def xack(self, *args, **kwargs) -> int:
        return 1

    async def aclose(self) -> None:
        return None


def _pick_db_name() -> str:
    if settings.mongodb_db:
        return settings.mongodb_db
    try:
        path = urlsplit(settings.mongodb_url).path.lstrip("/")
        if path:
            return path.split("/", 1)[0]
    except Exception:
        pass
    return "coride"


async def connect(retries: int = 12) -> None:
    global mongo_client, database, redis, redis_mode
    mongo_client = AsyncMongoClient(
        settings.mongodb_url,
        tz_aware=True,
        serverSelectionTimeoutMS=5000,
    )
    for attempt in range(retries):
        try:
            await mongo_client.admin.command("ping")
            break
        except Exception as exc:
            log.warning("mongodb not ready (%s), retry %s/%s", exc, attempt + 1, retries)
            if attempt + 1 == retries:
                raise RuntimeError(f"could not connect to mongodb: {exc}") from exc
            await asyncio.sleep(1.5)

    db_name = _pick_db_name()
    try:
        database = mongo_client[db_name]
    except ConfigurationError:
        database = mongo_client["coride"]
    log.info("connected to mongodb database=%s", database.name)

    if not settings.redis_url or settings.redis_url.startswith("memory://"):
        redis = InMemoryRedis()
        redis_mode = "memory"
        log.info("using built-in in-memory pub/sub & locks (MongoDB-only mode)")
        return

    client = aioredis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=5,
    )
    try:
        await client.ping()
        redis = client
        redis_mode = "redis"
        log.info("connected to redis at %s", settings.redis_url)
    except Exception as exc:
        await client.aclose()
        if not settings.redis_fallback_in_memory:
            raise RuntimeError(f"could not connect to redis at {settings.redis_url}: {exc}") from exc
        log.warning(
            "redis unavailable (%s); falling back to in-memory shim for local dev. "
            "Set REDIS_FALLBACK_IN_MEMORY=false to require real Redis.",
            exc,
        )
        redis = InMemoryRedis()
        redis_mode = "memory"


async def close() -> None:
    global mongo_client, database, redis
    if mongo_client is not None:
        await mongo_client.close()
        mongo_client = None
        database = None
    if redis is not None:
        await redis.aclose()
        redis = None


async def ensure_schema() -> None:
    """Create MongoDB indexes idempotently."""
    await database["users"].create_index([("email", ASCENDING)], unique=True)
    await database["users"].create_index([("google_sub", ASCENDING)], unique=True, sparse=True)
    await database["user_sessions"].create_index([("token_hash", ASCENDING)], unique=True)
    await database["user_sessions"].create_index([("user_id", ASCENDING)])
    await database["kyc_verifications"].create_index([("user_id", ASCENDING)], unique=True)

    await database["ride_pools"].create_index([("pickup_geom", "2dsphere")])
    await database["ride_pools"].create_index([("drop_geom", "2dsphere")])
    await database["ride_pools"].create_index([
        ("status", ASCENDING),
        ("gender_policy", ASCENDING),
        ("pickup_h3_cell", ASCENDING),
        ("drop_h3_cell", ASCENDING),
        ("window_start", ASCENDING),
    ])

    await database["pool_members"].create_index(
        [("pool_id", ASCENDING), ("user_id", ASCENDING)], unique=True
    )
    await database["pool_members"].create_index([("user_id", ASCENDING)])

    await database["pool_requests"].create_index(
        [("pool_id", ASCENDING), ("requester_id", ASCENDING)], unique=True
    )

    await database["payment_dues"].create_index(
        [("pool_id", ASCENDING), ("payer_id", ASCENDING)], unique=True
    )
    await database["payment_dues"].create_index([("payer_id", ASCENDING), ("status", ASCENDING)])
    await database["payment_dues"].create_index([("payee_id", ASCENDING), ("status", ASCENDING)])

    await database["ride_ratings"].create_index(
        [("pool_id", ASCENDING), ("rater_id", ASCENDING), ("ratee_id", ASCENDING)], unique=True
    )

    await database["chat_messages"].create_index([("pool_id", ASCENDING), ("created_at", ASCENDING)])
    await database["chat_reads"].create_index(
        [("pool_id", ASCENDING), ("user_id", ASCENDING)], unique=True
    )

    await database["safety_events"].create_index([("share_token", ASCENDING)], unique=True)
    await database["safety_events"].create_index([("pool_id", ASCENDING)])
    log.info("mongodb indexes ensured")
