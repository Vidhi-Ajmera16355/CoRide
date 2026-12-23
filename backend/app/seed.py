"""Idempotent demo seed for MongoDB. Runs on every API start; safe to re-run."""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

import h3

from . import db
from .config import settings
from .providers import MockKycProvider, MockUpiLedgerProvider as Ledger
from .security import hash_password

log = logging.getLogger("coride.seed")
PASSWORD = "password123"

USERS = [
    dict(email="ananya@example.com", name="Ananya Sharma", gender="FEMALE", org="Swiggy",
         phone="9876543201", bio="Product designer. Early flights, quiet rides, podcasts on."),
    dict(email="priya@example.com", name="Priya Nair", gender="FEMALE", org="Flipkart",
         phone="9876543202", bio="Backend engineer, frequent BLR-HYD flyer."),
    dict(email="rohan@example.com", name="Rohan Verma", gender="MALE", org="Razorpay",
         phone="9876543203", bio="Payments engineer. Travels light, punctual."),
    dict(email="kabir@example.com", name="Kabir Mehta", gender="MALE", org="IISc",
         phone="9876543204", bio="Research scholar and weekend road-tripper."),
]

# (lat, lng) approximations for demo use
HSR = (12.9116, 77.6474)
KIA_T2 = (13.1969, 77.7130)
KORAMANGALA = (12.9352, 77.6245)
KIA_T1 = (13.1989, 77.7068)
WHITEFIELD = (12.9863, 77.7370)
COORG = (12.4244, 75.7382)

POOLS = [
    dict(creator="ananya@example.com", pool_type="AIRPORT_DROP", policy="WOMEN_ONLY",
         pn="HSR Layout Sector 2", dn="KIA Terminal 2", p=HSR, d=KIA_T2, flight="AI-505",
         seats=3, fare=120_000, start_h=3),
    dict(creator="rohan@example.com", pool_type="AIRPORT_DROP", policy="OPEN",
         pn="Koramangala 4th Block", dn="KIA Terminal 1", p=KORAMANGALA, d=KIA_T1, flight="6E-214",
         seats=3, fare=105_000, start_h=4),
    dict(creator="kabir@example.com", pool_type="OUTSTATION", policy="MEN_ONLY",
         pn="Whitefield ITPL", dn="Coorg (Madikeri)", p=WHITEFIELD, d=COORG, flight=None,
         seats=4, fare=480_000, start_h=30),
]


def _geojson_point(lat: float, lng: float) -> dict:
    return {"type": "Point", "coordinates": [lng, lat]}


async def run_seed() -> None:
    pw_hash = hash_password(PASSWORD)
    now = datetime.now(timezone.utc)
    database = db.database
    ids: dict[str, str] = {}

    for u in USERS:
        existing = await database["users"].find_one({"email": u["email"]}, {"_id": 1})
        if existing:
            ids[u["email"]] = existing["_id"]
        else:
            uid = str(uuid.uuid4())
            await database["users"].insert_one({
                "_id": uid,
                "email": u["email"],
                "password_hash": pw_hash,
                "full_name": u["name"],
                "phone_masked": f"+91-XXXXX-XX{u['phone'][-2:]}",
                "bio": u["bio"],
                "org_badge": u["org"],
                "avatar_url": None,
                "avg_rating": 4.8,
                "completed_trips": 12,
                "created_at": now,
                "updated_at": now,
            })
            ids[u["email"]] = uid
        await MockKycProvider.verify(database, ids[u["email"]], u["gender"], f"seed-kyc-{u['email']}")

    for sp in POOLS:
        creator = ids[sp["creator"]]
        ws = now + timedelta(hours=sp["start_h"])
        we = ws + timedelta(minutes=45)
        existing = await database["ride_pools"].find_one(
            {"creator_id": creator, "pickup_neighborhood": sp["pn"]}
        )
        if existing:
            if existing["window_end"] < now:
                await database["ride_pools"].update_one(
                    {"_id": existing["_id"]},
                    {"$set": {"window_start": ws, "window_end": we, "updated_at": now}},
                )
            continue

        res = settings.h3_resolution
        pid = str(uuid.uuid4())
        await database["ride_pools"].insert_one({
            "_id": pid,
            "creator_id": creator,
            "pool_type": sp["pool_type"],
            "gender_policy": sp["policy"],
            "status": "OPEN",
            "pickup_neighborhood": sp["pn"],
            "drop_neighborhood": sp["dn"],
            "pickup_h3_cell": h3.latlng_to_cell(*sp["p"], res),
            "drop_h3_cell": h3.latlng_to_cell(*sp["d"], res),
            "pickup_geom": _geojson_point(*sp["p"]),
            "drop_geom": _geojson_point(*sp["d"]),
            "window_start": ws,
            "window_end": we,
            "flight_number": sp["flight"],
            "flight_delay_mins": 0,
            "max_seats": sp["seats"],
            "occupied_seats": 1,
            "base_cab_fare_paise": sp["fare"],
            "per_seat_fare_paise": sp["fare"],
            "version": 1,
            "created_at": now,
            "updated_at": now,
        })
        await database["pool_members"].insert_one({
            "_id": str(uuid.uuid4()),
            "pool_id": pid,
            "user_id": creator,
            "is_creator": True,
            "exact_pickup_geom": _geojson_point(*sp["p"]),
            "seat_count": 1,
            "joined_at": now,
        })
        await Ledger.record(
            database, pid, creator, "PRE_AUTH_HOLD", sp["fare"],
            f"hold:{pid}:{creator}", {"seed": True},
        )
    log.info("seed complete")


if __name__ == "__main__":
    async def _main():
        await db.connect()
        await db.ensure_schema()
        await run_seed()
        await db.close()

    asyncio.run(_main())
