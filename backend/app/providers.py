"""Local, zero-cost mock adapters: routing, flights, UPI ledger, KYC."""
import hashlib
import math
import uuid
from datetime import datetime, timezone
from typing import Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

AVG_SPEED_KMH = 28.0
MAX_DETOUR_MINS = 15.0


class MockRoutingProvider:
    """Offline Haversine distance + detour ETA calculator (28 km/h average)."""

    @staticmethod
    def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
        r = 6371.0088
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dphi = p2 - p1
        dl = math.radians(lng2 - lng1)
        a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * r * math.asin(math.sqrt(a))

    @classmethod
    def eta_minutes(cls, km: float) -> float:
        return km / AVG_SPEED_KMH * 60.0

    @classmethod
    def detour_minutes(
        cls,
        pool_pickup: tuple[float, float],
        pool_drop: tuple[float, float],
        req_pickup: tuple[float, float],
        req_drop: Optional[tuple[float, float]] = None,
    ) -> float:
        """Extra minutes for the route pool_pickup -> req_pickup -> pool_drop (-> req_drop)
        compared with the direct pool_pickup -> pool_drop trip."""
        h = cls.haversine_km
        direct = h(*pool_pickup, *pool_drop)
        via = h(*pool_pickup, *req_pickup) + h(*req_pickup, *pool_drop)
        extra_km = max(via - direct, 0.0)
        if req_drop is not None:
            extra_km += h(*pool_drop, *req_drop)
        return round(cls.eta_minutes(extra_km), 2)

    @staticmethod
    def within_cap(detour_mins: float) -> bool:
        return detour_mins <= MAX_DETOUR_MINS

    @staticmethod
    def interpolate(a: tuple[float, float], b: tuple[float, float], t: float) -> tuple[float, float]:
        t = max(0.0, min(1.0, t))
        return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


class MockFlightProvider:
    """Local flight simulator."""

    FLIGHTS = {
        "6E-214": {"airline": "IndiGo", "route": "BLR-DEL", "terminal": "T1"},
        "AI-505": {"airline": "Air India", "route": "BLR-BOM", "terminal": "T2"},
        "UK-812": {"airline": "Vistara", "route": "BLR-HYD", "terminal": "T2"},
    }
    DELAY_STEPS = [15, 30, 45, 60, 90]

    @classmethod
    def lookup(cls, flight_number: str) -> Optional[dict]:
        info = cls.FLIGHTS.get(flight_number.upper())
        return {"flight_number": flight_number.upper(), **info} if info else None

    @classmethod
    def simulate_delay(cls, current_delay: int) -> int:
        """Demo behaviour: each simulated delay event pushes the flight to the next step."""
        for step in cls.DELAY_STEPS:
            if step > current_delay:
                return step
        return cls.DELAY_STEPS[-1]


class MockUpiLedgerProvider:
    """Append-only, idempotent ledger on MongoDB. All amounts are integer paise."""

    TYPES = ("PRE_AUTH_HOLD", "CAPTURE", "REFUND", "PLATFORM_FEE")

    @classmethod
    async def record(
        cls,
        database,
        pool_id: str,
        user_id: str,
        tx_type: str,
        amount_paise: int,
        idempotency_key: str,
        metadata: Optional[dict] = None,
    ) -> bool:
        if tx_type not in cls.TYPES:
            raise ValueError(f"bad tx_type {tx_type}")
        if not isinstance(amount_paise, int) or isinstance(amount_paise, bool):
            raise TypeError("amount_paise must be an int")
        try:
            await database["ledger_transactions"].insert_one({
                "_id": str(uuid.uuid4()),
                "pool_id": str(pool_id),
                "user_id": str(user_id),
                "tx_type": tx_type,
                "amount_paise": amount_paise,
                "idempotency_key": idempotency_key,
                "metadata": metadata or {},
                "created_at": datetime.now(timezone.utc),
            })
            return True
        except DuplicateKeyError:
            return False  # duplicate request, safely ignored


class MockKycProvider:
    """Stores only a SHA-256 token hash, status and verified gender - never raw KYC data."""

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    @classmethod
    async def verify(
        cls, database, user_id: str, gender: str, document_token: str
    ) -> dict:
        now = datetime.now(timezone.utc)
        h = cls.hash_token(document_token or f"mock-kyc-{user_id}")
        doc = await database["kyc_verifications"].find_one_and_update(
            {"user_id": str(user_id)},
            {
                "$set": {
                    "status": "VERIFIED",
                    "verified_gender": gender,
                    "kyc_token_hash": h,
                    "verified_at": now,
                    "updated_at": now,
                },
                "$setOnInsert": {"_id": str(uuid.uuid4()), "user_id": str(user_id)},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return {
            "status": doc["status"],
            "verified_gender": doc["verified_gender"],
            "verified_at": doc["verified_at"],
        }
