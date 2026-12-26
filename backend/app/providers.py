"""Core domain helpers: routing math, direct payment dues, and admin-reviewed KYC."""
import hashlib
import math
import uuid
from datetime import datetime, timezone
from typing import Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

AVG_SPEED_KMH = 28.0
MAX_DETOUR_MINS = 15.0


class RoutingMath:
    """Offline Haversine distance + detour ETA helper."""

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


class PaymentDueService:
    """Direct peer-to-peer payment dues (Cash or UPI). Whole rupees; no gateway or platform fee."""

    STATES = ("DUE", "MARKED_PAID", "CONFIRMED", "DISPUTED", "WAIVED")
    METHODS = ("UPI", "CASH")

    @staticmethod
    def whole_rupees_paise(amount_paise: int) -> int:
        return (int(amount_paise) // 100) * 100

    @classmethod
    async def create_due(
        cls,
        database,
        pool_id: str,
        payer_id: str,
        payee_id: str,
        amount_paise: int,
        payee_upi_id: Optional[str] = None,
    ) -> bool:
        if payer_id == payee_id:
            return False
        whole_paise = cls.whole_rupees_paise(amount_paise)
        now = datetime.now(timezone.utc)
        try:
            await database["payment_dues"].insert_one({
                "_id": str(uuid.uuid4()),
                "pool_id": str(pool_id),
                "payer_id": str(payer_id),
                "payee_id": str(payee_id),
                "amount_paise": whole_paise,
                "amount_rupees": whole_paise // 100,
                "payee_upi_id": payee_upi_id,
                "status": "DUE",
                "method": None,
                "reference": None,
                "marked_paid_at": None,
                "confirmed_at": None,
                "created_at": now,
                "updated_at": now,
            })
            return True
        except DuplicateKeyError:
            return False


class KycService:
    """Admin-reviewed KYC. Stores ID document temporarily until review, then deletes it."""

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    @classmethod
    async def submit(
        cls,
        database,
        user_id: str,
        requested_gender: str,
        document_type: str,
        document_data: str,
    ) -> dict:
        now = datetime.now(timezone.utc)
        doc_hash = cls.hash_token(f"{user_id}:{document_type}:{document_data[:64]}")
        doc = await database["kyc_verifications"].find_one_and_update(
            {"user_id": str(user_id)},
            {
                "$set": {
                    "status": "PENDING",
                    "requested_gender": requested_gender,
                    "verified_gender": None,
                    "document_type": document_type,
                    "document_data": document_data,
                    "kyc_token_hash": doc_hash,
                    "submitted_at": now,
                    "reviewed_at": None,
                    "reviewed_by": None,
                    "review_notes": None,
                    "updated_at": now,
                },
                "$setOnInsert": {"_id": str(uuid.uuid4()), "user_id": str(user_id)},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return {
            "status": doc["status"],
            "requested_gender": doc["requested_gender"],
            "submitted_at": doc["submitted_at"],
        }

    @classmethod
    async def review(
        cls,
        database,
        user_id: str,
        reviewer_id: str,
        approve: bool,
        notes: Optional[str] = None,
    ) -> Optional[dict]:
        now = datetime.now(timezone.utc)
        existing = await database["kyc_verifications"].find_one({"user_id": str(user_id)})
        if not existing:
            return None
        new_status = "VERIFIED" if approve else "REJECTED"
        verified_gender = existing.get("requested_gender") if approve else None
        doc = await database["kyc_verifications"].find_one_and_update(
            {"user_id": str(user_id)},
            {
                "$set": {
                    "status": new_status,
                    "verified_gender": verified_gender,
                    "verified_at": now if approve else None,
                    "reviewed_at": now,
                    "reviewed_by": str(reviewer_id),
                    "review_notes": notes,
                    "updated_at": now,
                },
                "$unset": {"document_data": ""},
            },
            return_document=ReturnDocument.AFTER,
        )
        return doc
