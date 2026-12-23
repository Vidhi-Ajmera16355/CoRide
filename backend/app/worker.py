"""Async background worker: consumes the `coride_events` Redis Stream via consumer group `coride_workers`."""
import asyncio
import json
import logging
import os
import socket
from datetime import datetime, timezone

from redis.exceptions import ResponseError

from . import db
from .config import GROUP, STREAM
from .events import announce

logging.basicConfig(level=logging.INFO, format="%(asctime)s worker %(levelname)s %(message)s")
log = logging.getLogger("coride.worker")
CONSUMER = f"{socket.gethostname()}-{os.getpid()}"


async def on_request_created(p: dict) -> None:
    await announce(
        p["pool_id"],
        f"{p['requester_name']} asked to join this pool. Members can approve or reject.",
        "request",
    )


async def on_member_approved(p: dict) -> None:
    await announce(
        p["pool_id"],
        f"A new rider joined. {p['occupied_seats']} seats filled, fare now "
        f"\u20b9{p['per_seat_fare_paise'] / 100:.2f} per seat.",
        "member",
    )
    if p["pool_status"] == "LOCKED":  # pool full: stale pending requests can no longer be honoured
        res = await db.database["pool_requests"].update_many(
            {"pool_id": p["pool_id"], "status": "PENDING"},
            {"$set": {"status": "EXPIRED", "updated_at": datetime.now(timezone.utc)}},
        )
        log.info("pool %s full, expired pending requests (matched=%s)", p["pool_id"], res.modified_count)


async def on_flight_delayed(p: dict) -> None:
    await announce(
        p["pool_id"],
        f"Flight {p['flight_number']} delayed by {p['flight_delay_mins']} min. Pool window shifted to "
        f"{p['window_start']} \u2013 {p['window_end']}.",
        "flight",
    )


async def on_sos(p: dict) -> None:
    log.warning(
        "SOS pool=%s by=%s at (%s,%s) token=%s",
        p["pool_id"], p["triggered_by"], p["lat"], p["lng"], p["share_token"],
    )
    await announce(
        p["pool_id"],
        f"\U0001f6a8 SOS triggered by {p['triggered_by_name']}. Live location: /track/{p['share_token']}",
        "sos",
    )


HANDLERS = {
    "pool.request.created": on_request_created,
    "pool.member.approved": on_member_approved,
    "flight.delayed": on_flight_delayed,
    "safety.sos": on_sos,
}


async def dispatch_event(event_type: str | None, payload: dict) -> None:
    handler = HANDLERS.get(event_type or "")
    if handler:
        await handler(payload)
    else:
        log.info("ignoring %s", event_type)


async def process(msg_id: str, fields: dict) -> None:
    try:
        await dispatch_event(fields.get("type"), json.loads(fields["payload"]))
        log.info("handled %s %s", fields.get("type"), msg_id)
    except Exception:
        log.exception("failed handling %s", msg_id)
    finally:
        await db.redis.xack(STREAM, GROUP, msg_id)


async def main() -> None:
    await db.connect()
    if db.redis_mode != "redis":
        log.warning(
            "Real Redis is not available (running in memory mode). "
            "Events are already processed inline by the API process; worker exiting."
        )
        await db.close()
        return

    try:
        await db.redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise
    log.info("worker %s listening on %s/%s", CONSUMER, STREAM, GROUP)
    cursor = "0"
    while True:
        resp = await db.redis.xreadgroup(
            GROUP, CONSUMER, {STREAM: cursor}, count=20, block=5000 if cursor == ">" else None
        )
        entries = resp[0][1] if resp else []
        if cursor == "0" and not entries:
            cursor = ">"
            continue
        for msg_id, fields in entries:
            await process(msg_id, fields)


if __name__ == "__main__":
    asyncio.run(main())
