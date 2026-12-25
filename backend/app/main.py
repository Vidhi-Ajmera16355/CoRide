import asyncio
import json
import logging
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

import h3
import jwt
from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from . import db
from .config import settings
from .events import emit, notify_pool
from .providers import (
    MAX_DETOUR_MINS,
    KycService,
    LedgerService as Ledger,
    RoutingMath as Routing,
)
from .rate_limit import rate_limit
from .security import create_token, decode_token, hash_password, mask_phone, verify_password
from .ws_manager import hub

log = logging.getLogger("coride.api")
logging.basicConfig(level=logging.INFO)

PoolType = Literal["AIRPORT_DROP", "AIRPORT_PICKUP", "CITY_CORRIDOR", "OUTSTATION"]
RideMode = Literal["CAB_POOL", "DRIVER_RIDE"]
RoleMode = Literal["PASSENGER", "DRIVER"]
GenderPolicy = Literal["OPEN", "WOMEN_ONLY", "MEN_ONLY"]
POLICY_GENDER = {"WOMEN_ONLY": "FEMALE", "MEN_ONLY": "MALE"}
OPEN_STATUSES = ["OPEN", "PENDING_APPROVAL"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _geojson_point(lat: float, lng: float) -> dict:
    return {"type": "Point", "coordinates": [lng, lat]}


def _point_latlng(geom: dict) -> tuple[float, float]:
    lng, lat = geom["coordinates"]
    return lat, lng


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    await db.ensure_schema()
    yield
    await db.close()


app = FastAPI(title="CoRide API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --------------------------------------------------------------------------- helpers

bearer = HTTPBearer(auto_error=False)


async def _user_with_kyc(user_id: str) -> Optional[dict]:
    u = await db.database["users"].find_one({"_id": str(user_id)})
    if not u:
        return None
    k = await db.database["kyc_verifications"].find_one({"user_id": u["_id"]})
    return {
        "id": u["_id"],
        "email": u["email"],
        "full_name": u["full_name"],
        "phone_masked": u.get("phone_masked"),
        "bio": u.get("bio"),
        "org_badge": u.get("org_badge"),
        "avatar_url": u.get("avatar_url"),
        "avg_rating": float(u.get("avg_rating", 5.0)),
        "completed_trips": int(u.get("completed_trips", 0)),
        "city": u.get("city"),
        "emergency_contact": u.get("emergency_contact"),
        "role_mode": u.get("role_mode", "PASSENGER"),
        "vehicle": u.get("vehicle"),
        "role": u.get("role", "USER"),
        "is_blocked": bool(u.get("is_blocked", False)),
        "kyc_status": k["status"] if k else None,
        "verified_gender": k.get("verified_gender") if k else None,
    }


async def current_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer)) -> dict:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    try:
        uid = str(uuid.UUID(decode_token(creds.credentials)))
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(401, "Invalid or expired token")
    u = await _user_with_kyc(uid)
    if not u:
        raise HTTPException(401, "Unknown user")
    if u.get("is_blocked"):
        raise HTTPException(403, "Account suspended")
    return u


async def require_admin(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "ADMIN":
        raise HTTPException(403, "Admin privileges required")
    return user


def own_profile(u: dict) -> dict:
    return {**u, "kyc_verified": u["kyc_status"] == "VERIFIED"}


# Gender isolation uses only kyc_verifications with status == 'VERIFIED' from MongoDB.
# No client-supplied gender value is ever trusted.
async def visible_policy_filter(user_id: str) -> dict:
    k = await db.database["kyc_verifications"].find_one({"user_id": str(user_id)})
    if k and k.get("status") == "VERIFIED":
        if k.get("verified_gender") == "FEMALE":
            return {"gender_policy": {"$in": ["OPEN", "WOMEN_ONLY"]}}
        if k.get("verified_gender") == "MALE":
            return {"gender_policy": {"$in": ["OPEN", "MEN_ONLY"]}}
    return {"gender_policy": "OPEN"}


async def _users_map(user_ids: list[str]) -> tuple[dict[str, dict], dict[str, dict]]:
    unique_ids = list({str(uid) for uid in user_ids})
    if not unique_ids:
        return {}, {}
    users_cursor = db.database["users"].find({"_id": {"$in": unique_ids}})
    kyc_cursor = db.database["kyc_verifications"].find({"user_id": {"$in": unique_ids}})
    users = {u["_id"]: u async for u in users_cursor}
    kycs = {k["user_id"]: k async for k in kyc_cursor}
    return users, kycs


def pool_public(doc: dict, creator: Optional[dict], creator_kyc: Optional[dict]) -> dict:
    free = doc["occupied_seats"] < doc["max_seats"]
    ride_mode = doc.get("ride_mode", "CAB_POOL")
    projected = (
        doc["per_seat_fare_paise"]
        if ride_mode == "DRIVER_RIDE" and free
        else (doc["base_cab_fare_paise"] // (doc["occupied_seats"] + 1) if free else None)
    )
    return {
        "id": doc["_id"],
        "creator_id": doc["creator_id"],
        "ride_mode": ride_mode,
        "pool_type": doc["pool_type"],
        "gender_policy": doc["gender_policy"],
        "status": doc["status"],
        "pickup_neighborhood": doc["pickup_neighborhood"],
        "drop_neighborhood": doc["drop_neighborhood"],
        "pickup_h3_cell": doc["pickup_h3_cell"],
        "drop_h3_cell": doc["drop_h3_cell"],
        "window_start": doc["window_start"],
        "window_end": doc["window_end"],
        "flight_number": doc.get("flight_number"),
        "flight_delay_mins": doc.get("flight_delay_mins", 0),
        "max_seats": doc["max_seats"],
        "occupied_seats": doc["occupied_seats"],
        "base_cab_fare_paise": doc["base_cab_fare_paise"],
        "per_seat_fare_paise": doc["per_seat_fare_paise"],
        "vehicle": doc.get("vehicle"),
        "version": doc.get("version", 1),
        "creator_name": creator["full_name"] if creator else "Unknown",
        "creator_org": creator.get("org_badge") if creator else None,
        "creator_rating": float(creator.get("avg_rating", 5.0)) if creator else 5.0,
        "creator_kyc_verified": bool(creator_kyc and creator_kyc.get("status") == "VERIFIED"),
        "projected_per_seat_paise": projected,
    }


async def _pools_public_list(docs: list[dict]) -> list[dict]:
    users, kycs = await _users_map([d["creator_id"] for d in docs])
    return [pool_public(d, users.get(d["creator_id"]), kycs.get(d["creator_id"])) for d in docs]


def _profile_public(u: dict, k: Optional[dict]) -> dict:
    return {
        "user_id": u["_id"],
        "full_name": u["full_name"],
        "phone_masked": u.get("phone_masked"),
        "bio": u.get("bio"),
        "org_badge": u.get("org_badge"),
        "avatar_url": u.get("avatar_url"),
        "avg_rating": float(u.get("avg_rating", 5.0)),
        "completed_trips": int(u.get("completed_trips", 0)),
        "kyc_verified": bool(k and k.get("status") == "VERIFIED"),
        "verified_gender": k.get("verified_gender") if k else None,
    }


async def lock_release(key: str, token: str) -> None:
    lua = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
    await db.redis.eval(lua, 1, key, token)


async def get_visible_pool(pool_id: uuid.UUID, user_id: str) -> dict:
    pid = str(pool_id)
    vis = await visible_policy_filter(user_id)
    doc = await db.database["ride_pools"].find_one({"_id": pid, **vis})
    if doc:
        return doc
    exists = await db.database["ride_pools"].find_one({"_id": pid}, {"_id": 1})
    if not exists:
        raise HTTPException(404, "Pool not found")
    raise HTTPException(403, "This pool is restricted by its gender policy")


async def require_member(pool_id: uuid.UUID, user_id: str) -> dict:
    m = await db.database["pool_members"].find_one({"pool_id": str(pool_id), "user_id": str(user_id)})
    if not m:
        raise HTTPException(403, "Only pool members can do this")
    return m


# --------------------------------------------------------------------------- schemas


class RegisterIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=20)
    bio: Optional[str] = Field(default=None, max_length=280)
    org_badge: Optional[str] = Field(default=None, max_length=60)


class LoginIn(BaseModel):
    email: str
    password: str


class KycSubmitIn(BaseModel):
    gender: Literal["FEMALE", "MALE", "OTHER"]
    document_type: Literal["AADHAAR", "PASSPORT", "DRIVING_LICENSE", "GOVT_ID"] = "GOVT_ID"
    document_data: str = Field(min_length=16, max_length=2_000_000)


class KycReviewIn(BaseModel):
    approve: bool
    notes: Optional[str] = Field(default=None, max_length=500)


class LatLng(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class VehicleIn(BaseModel):
    make_model: str = Field(min_length=2, max_length=80)
    plate_number: str = Field(min_length=4, max_length=24)
    color: Optional[str] = Field(default=None, max_length=32)
    seat_capacity: int = Field(default=4, ge=1, le=6)


class ProfileUpdateIn(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=20)
    bio: Optional[str] = Field(default=None, max_length=280)
    org_badge: Optional[str] = Field(default=None, max_length=60)
    city: Optional[str] = Field(default=None, max_length=80)
    emergency_contact: Optional[str] = Field(default=None, max_length=40)
    role_mode: Optional[RoleMode] = None
    vehicle: Optional[VehicleIn] = None


class BlockUserIn(BaseModel):
    blocked: bool


class PoolCreateIn(BaseModel):
    ride_mode: RideMode = "CAB_POOL"
    pool_type: PoolType
    gender_policy: GenderPolicy = "OPEN"
    pickup_neighborhood: str = Field(min_length=1, max_length=120)
    drop_neighborhood: str = Field(min_length=1, max_length=120)
    pickup: LatLng
    drop: LatLng
    window_start: datetime
    window_end: datetime
    flight_number: Optional[str] = Field(default=None, max_length=12)
    max_seats: int = Field(ge=1, le=6)
    base_cab_fare_paise: int = Field(gt=0)


class SearchIn(BaseModel):
    pickup: LatLng
    drop: LatLng
    pool_type: Optional[PoolType] = None
    depart_after: Optional[datetime] = None
    depart_before: Optional[datetime] = None


class JoinRequestIn(BaseModel):
    pickup: LatLng
    drop: Optional[LatLng] = None


class FlightDelayIn(BaseModel):
    delay_mins: Optional[int] = Field(default=None, ge=0, le=720)


class SosIn(BaseModel):
    location: Optional[LatLng] = None


# --------------------------------------------------------------------------- health & auth


@app.get("/health")
async def health():
    db_ok = redis_ok = False
    try:
        res = await db.database.command("ping")
        db_ok = bool(res.get("ok"))
        redis_ok = bool(await db.redis.ping())
    except Exception:
        pass
    return {
        "status": "ok" if db_ok and redis_ok else "degraded",
        "mongodb": db_ok,
        "redis": redis_ok,
        "redis_mode": db.redis_mode,
    }


@app.post("/auth/register", status_code=201, dependencies=[Depends(rate_limit("auth_register", 10, 60))])
async def register(body: RegisterIn):
    email = body.email.lower()
    now = _utcnow()
    uid = str(uuid.uuid4())
    role = "ADMIN" if email in settings.admin_emails else "USER"
    try:
        await db.database["users"].insert_one({
            "_id": uid,
            "email": email,
            "password_hash": hash_password(body.password),
            "full_name": body.full_name,
            "phone_masked": mask_phone(body.phone),
            "bio": body.bio,
            "org_badge": body.org_badge,
            "city": None,
            "emergency_contact": None,
            "avatar_url": None,
            "avg_rating": 5.0,
            "completed_trips": 0,
            "role_mode": "PASSENGER",
            "vehicle": None,
            "role": role,
            "is_blocked": False,
            "created_at": now,
            "updated_at": now,
        })
    except DuplicateKeyError:
        raise HTTPException(409, "Email already registered")
    return {"access_token": create_token(uid), "token_type": "bearer"}


@app.post("/auth/login", dependencies=[Depends(rate_limit("auth_login", 15, 60))])
async def login(body: LoginIn):
    email = body.email.lower()
    row = await db.database["users"].find_one(
        {"email": email}, {"_id": 1, "password_hash": 1, "is_blocked": 1, "role": 1}
    )
    if not row or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Invalid credentials")
    if row.get("is_blocked"):
        raise HTTPException(403, "Account suspended")
    if email in settings.admin_emails and row.get("role") != "ADMIN":
        await db.database["users"].update_one({"_id": row["_id"]}, {"$set": {"role": "ADMIN"}})
    return {"access_token": create_token(row["_id"]), "token_type": "bearer"}


@app.get("/me")
async def me(user: dict = Depends(current_user)):
    return own_profile(user)


@app.patch("/me")
async def update_me(body: ProfileUpdateIn, user: dict = Depends(current_user)):
    updates: dict = {"updated_at": _utcnow()}
    if body.full_name is not None:
        updates["full_name"] = body.full_name.strip()
    if body.phone is not None:
        updates["phone_masked"] = mask_phone(body.phone)
    if body.bio is not None:
        updates["bio"] = body.bio.strip() or None
    if body.org_badge is not None:
        updates["org_badge"] = body.org_badge.strip() or None
    if body.city is not None:
        updates["city"] = body.city.strip() or None
    if body.emergency_contact is not None:
        updates["emergency_contact"] = body.emergency_contact.strip() or None
    if body.vehicle is not None:
        updates["vehicle"] = body.vehicle.model_dump()
    if body.role_mode is not None:
        next_vehicle = updates.get("vehicle") if "vehicle" in updates else user.get("vehicle")
        if body.role_mode == "DRIVER" and not next_vehicle:
            raise HTTPException(422, "Add vehicle details before switching to Driver mode")
        updates["role_mode"] = body.role_mode

    await db.database["users"].update_one({"_id": user["id"]}, {"$set": updates})
    return own_profile(await _user_with_kyc(user["id"]))


@app.post("/kyc/submit", status_code=202, dependencies=[Depends(rate_limit("kyc_submit", 5, 300))])
async def kyc_submit(body: KycSubmitIn, user: dict = Depends(current_user)):
    """Submit ID document for admin review. Never self-approves gender."""
    return await KycService.submit(
        db.database, user["id"], body.gender, body.document_type, body.document_data
    )


@app.get("/kyc/status")
async def kyc_status(user: dict = Depends(current_user)):
    doc = await db.database["kyc_verifications"].find_one(
        {"user_id": user["id"]}, {"document_data": 0}
    )
    if not doc:
        return {"status": "NOT_SUBMITTED", "verified_gender": None}
    return {
        "status": doc["status"],
        "requested_gender": doc.get("requested_gender"),
        "verified_gender": doc.get("verified_gender"),
        "submitted_at": doc.get("submitted_at"),
        "reviewed_at": doc.get("reviewed_at"),
        "review_notes": doc.get("review_notes"),
    }


@app.get("/admin/stats")
async def admin_stats(admin: dict = Depends(require_admin)):
    total_users = await db.database["users"].count_documents({})
    blocked_users = await db.database["users"].count_documents({"is_blocked": True})
    pending_kyc = await db.database["kyc_verifications"].count_documents({"status": "PENDING"})
    active_rides = await db.database["ride_pools"].count_documents(
        {"status": {"$in": ["OPEN", "PENDING_APPROVAL", "LOCKED", "IN_PROGRESS"]}}
    )
    return {
        "total_users": total_users,
        "blocked_users": blocked_users,
        "pending_kyc": pending_kyc,
        "active_rides": active_rides,
    }


@app.get("/admin/kyc/pending")
async def admin_pending_kyc(admin: dict = Depends(require_admin)):
    docs = await db.database["kyc_verifications"].find({"status": "PENDING"}).sort("submitted_at", ASCENDING).to_list(100)
    users, _ = await _users_map([d["user_id"] for d in docs])
    out = []
    for d in docs:
        u = users.get(d["user_id"], {})
        out.append({
            "user_id": d["user_id"],
            "full_name": u.get("full_name", "Unknown"),
            "email": u.get("email", ""),
            "requested_gender": d.get("requested_gender"),
            "document_type": d.get("document_type"),
            "document_data": d.get("document_data"),
            "submitted_at": d.get("submitted_at"),
        })
    return out


@app.post("/admin/kyc/{user_id}/review")
async def admin_kyc_review(
    user_id: uuid.UUID,
    body: KycReviewIn,
    admin: dict = Depends(require_admin),
):
    doc = await KycService.review(db.database, str(user_id), admin["id"], body.approve, body.notes)
    if not doc:
        raise HTTPException(404, "No KYC submission found for this user")
    return {
        "user_id": str(user_id),
        "status": doc["status"],
        "verified_gender": doc.get("verified_gender"),
        "document_deleted": "document_data" not in doc,
    }


@app.get("/admin/users")
async def admin_users(admin: dict = Depends(require_admin)):
    rows = await db.database["users"].find(
        {}, {"password_hash": 0}
    ).sort("created_at", DESCENDING).limit(200).to_list(200)
    _, kycs = await _users_map([r["_id"] for r in rows])
    return [
        {
            "id": r["_id"],
            "email": r["email"],
            "full_name": r["full_name"],
            "role": r.get("role", "USER"),
            "role_mode": r.get("role_mode", "PASSENGER"),
            "city": r.get("city"),
            "is_blocked": bool(r.get("is_blocked", False)),
            "kyc_status": kycs.get(r["_id"], {}).get("status", "NOT_SUBMITTED"),
            "verified_gender": kycs.get(r["_id"], {}).get("verified_gender"),
            "created_at": r.get("created_at"),
        }
        for r in rows
    ]


@app.post("/admin/users/{user_id}/block")
async def admin_block_user(
    user_id: uuid.UUID,
    body: BlockUserIn,
    admin: dict = Depends(require_admin),
):
    target = str(user_id)
    if target == admin["id"]:
        raise HTTPException(400, "Cannot block your own admin account")
    row = await db.database["users"].find_one_and_update(
        {"_id": target},
        {"$set": {"is_blocked": body.blocked, "updated_at": _utcnow()}},
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(404, "User not found")
    return {"id": target, "is_blocked": bool(row.get("is_blocked", False))}


@app.get("/admin/rides")
async def admin_rides(admin: dict = Depends(require_admin)):
    docs = await db.database["ride_pools"].find({}).sort("created_at", DESCENDING).limit(100).to_list(100)
    return await _pools_public_list(docs)


# --------------------------------------------------------------------------- pools


@app.get("/pools")
async def list_pools(
    pool_type: Optional[PoolType] = None,
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(current_user),
):
    query: dict = {"status": {"$in": OPEN_STATUSES}, **(await visible_policy_filter(user["id"]))}
    if pool_type is not None:
        query["pool_type"] = pool_type
    docs = await db.database["ride_pools"].find(query).sort("window_start", ASCENDING).limit(limit).to_list(limit)
    return await _pools_public_list(docs)


@app.post("/pools/search")
async def search_pools(body: SearchIn, user: dict = Depends(current_user)):
    res = settings.h3_resolution
    pick_cells = list(h3.grid_disk(h3.latlng_to_cell(body.pickup.lat, body.pickup.lng, res), settings.h3_k))
    drop_cells = list(h3.grid_disk(h3.latlng_to_cell(body.drop.lat, body.drop.lng, res), settings.h3_k))
    my_pool_ids = await db.database["pool_members"].distinct("pool_id", {"user_id": user["id"]})

    query: dict = {
        "status": {"$in": OPEN_STATUSES},
        "$expr": {"$lt": ["$occupied_seats", "$max_seats"]},
        "pickup_h3_cell": {"$in": pick_cells},
        "drop_h3_cell": {"$in": drop_cells},
        **(await visible_policy_filter(user["id"])),
    }
    if my_pool_ids:
        query["_id"] = {"$nin": my_pool_ids}
    if body.pool_type is not None:
        query["pool_type"] = body.pool_type
    if body.depart_after is not None:
        query["window_end"] = {"$gte": _as_utc(body.depart_after)}
    if body.depart_before is not None:
        query["window_start"] = {"$lte": _as_utc(body.depart_before)}

    docs = await db.database["ride_pools"].find(query).sort("window_start", ASCENDING).to_list(500)
    users, kycs = await _users_map([d["creator_id"] for d in docs])
    out = []
    for doc in docs:
        plat, plng = _point_latlng(doc["pickup_geom"])
        dlat, dlng = _point_latlng(doc["drop_geom"])
        detour = Routing.detour_minutes(
            (plat, plng), (dlat, dlng),
            (body.pickup.lat, body.pickup.lng), (body.drop.lat, body.drop.lng),
        )
        if Routing.within_cap(detour):
            pub = pool_public(doc, users.get(doc["creator_id"]), kycs.get(doc["creator_id"]))
            pub["detour_eta_mins"] = detour
            out.append(pub)
    out.sort(key=lambda x: (x["detour_eta_mins"], x["window_start"]))
    return out


@app.post("/pools", status_code=201, dependencies=[Depends(rate_limit("pool_create", 10, 60))])
async def create_pool(body: PoolCreateIn, user: dict = Depends(current_user)):
    ws = _as_utc(body.window_start)
    we = _as_utc(body.window_end)
    if we <= ws:
        raise HTTPException(422, "window_end must be after window_start")
    if body.ride_mode == "CAB_POOL" and body.max_seats < 2:
        raise HTTPException(422, "Cab pooling requires at least 2 seats")
    if body.ride_mode == "DRIVER_RIDE":
        if user.get("role_mode") != "DRIVER" or not user.get("vehicle"):
            raise HTTPException(403, "Switch to Driver mode and add vehicle details first")
    if body.gender_policy != "OPEN":
        need = POLICY_GENDER[body.gender_policy]
        if user["kyc_status"] != "VERIFIED" or user["verified_gender"] != need:
            raise HTTPException(
                403, f"{body.gender_policy} pools can only be created by KYC-verified {need.lower()} users"
            )
    flight = None
    if body.pool_type in ("AIRPORT_DROP", "AIRPORT_PICKUP") and body.flight_number:
        flight = body.flight_number.upper()
    res = settings.h3_resolution
    pcell = h3.latlng_to_cell(body.pickup.lat, body.pickup.lng, res)
    dcell = h3.latlng_to_cell(body.drop.lat, body.drop.lng, res)
    is_driver = body.ride_mode == "DRIVER_RIDE"
    per_seat = body.base_cab_fare_paise
    occupied = 0 if is_driver else 1
    now = _utcnow()
    pid = str(uuid.uuid4())

    doc = {
        "_id": pid,
        "creator_id": user["id"],
        "ride_mode": body.ride_mode,
        "pool_type": body.pool_type,
        "gender_policy": body.gender_policy,
        "status": "OPEN",
        "pickup_neighborhood": body.pickup_neighborhood,
        "drop_neighborhood": body.drop_neighborhood,
        "pickup_h3_cell": pcell,
        "drop_h3_cell": dcell,
        "pickup_geom": _geojson_point(body.pickup.lat, body.pickup.lng),
        "drop_geom": _geojson_point(body.drop.lat, body.drop.lng),
        "window_start": ws,
        "window_end": we,
        "flight_number": flight,
        "flight_delay_mins": 0,
        "max_seats": body.max_seats,
        "occupied_seats": occupied,
        "base_cab_fare_paise": body.base_cab_fare_paise,
        "per_seat_fare_paise": per_seat,
        "vehicle": user.get("vehicle") if is_driver else None,
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }
    await db.database["ride_pools"].insert_one(doc)
    await db.database["pool_members"].insert_one({
        "_id": str(uuid.uuid4()),
        "pool_id": pid,
        "user_id": user["id"],
        "is_creator": True,
        "exact_pickup_geom": _geojson_point(body.pickup.lat, body.pickup.lng),
        "seat_count": 0 if is_driver else 1,
        "joined_at": now,
    })
    if not is_driver:
        await Ledger.record(
            db.database, pid, user["id"], "PRE_AUTH_HOLD", per_seat, f"hold:{pid}:{user['id']}",
            {"reason": "creator seat", "per_seat_fare_paise": per_seat},
        )
    users, kycs = await _users_map([user["id"]])
    return pool_public(doc, users.get(user["id"]), kycs.get(user["id"]))


@app.get("/pools/{pool_id}/passengers")
async def pool_passengers(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    """Pre-ride transparency: verified co-passenger profiles (masked phone, no exact location)."""
    await get_visible_pool(pool_id, user["id"])
    members = await db.database["pool_members"].find({"pool_id": str(pool_id)}).sort("joined_at", ASCENDING).to_list(20)
    users, kycs = await _users_map([m["user_id"] for m in members])
    out = []
    for m in members:
        u = users.get(m["user_id"])
        if not u:
            continue
        out.append({
            **_profile_public(u, kycs.get(m["user_id"])),
            "is_creator": bool(m.get("is_creator")),
            "joined_at": m["joined_at"],
        })
    return out


@app.get("/pools/{pool_id}")
async def pool_detail(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    doc = await get_visible_pool(pool_id, user["id"])
    users, kycs = await _users_map([doc["creator_id"]])
    d = pool_public(doc, users.get(doc["creator_id"]), kycs.get(doc["creator_id"]))
    pid = str(pool_id)
    member = await db.database["pool_members"].find_one({"pool_id": pid, "user_id": user["id"]})
    d["is_member"] = member is not None
    d["is_creator"] = bool(member and member.get("is_creator"))
    if member:
        # Exact pickups are revealed only to approved members.
        members = await db.database["pool_members"].find({"pool_id": pid}).to_list(20)
        pickups = []
        for m in members:
            lat, lng = _point_latlng(m["exact_pickup_geom"])
            pickups.append({"user_id": m["user_id"], "lat": lat, "lng": lng})
        d["member_pickups"] = pickups
    req = await db.database["pool_requests"].find_one(
        {"pool_id": pid, "requester_id": user["id"]}, {"_id": 1, "status": 1}
    )
    d["my_request"] = {"id": req["_id"], "status": req["status"]} if req else None
    return d


# --------------------------------------------------------------------------- join requests


@app.post("/pools/{pool_id}/requests", status_code=201, dependencies=[Depends(rate_limit("pool_request", 20, 60))])
async def create_request(pool_id: uuid.UUID, body: JoinRequestIn, user: dict = Depends(current_user)):
    p = await get_visible_pool(pool_id, user["id"])  # 403 on gender mismatch
    pid = str(pool_id)
    if p["status"] not in OPEN_STATUSES:
        raise HTTPException(409, "Pool is not accepting requests")
    if p["occupied_seats"] >= p["max_seats"]:
        raise HTTPException(409, "Pool is full")
    if await db.database["pool_members"].find_one({"pool_id": pid, "user_id": user["id"]}, {"_id": 1}):
        raise HTTPException(409, "You are already in this pool")

    plat, plng = _point_latlng(p["pickup_geom"])
    dlat, dlng = _point_latlng(p["drop_geom"])
    drop = body.drop or LatLng(lat=dlat, lng=dlng)
    detour = Routing.detour_minutes(
        (plat, plng), (dlat, dlng),
        (body.pickup.lat, body.pickup.lng), (drop.lat, drop.lng),
    )
    if not Routing.within_cap(detour):
        raise HTTPException(
            422, f"Detour of {detour} min exceeds the {int(MAX_DETOUR_MINS)}-minute cap"
        )
    is_driver_ride = p.get("ride_mode") == "DRIVER_RIDE"
    needed = 1 if is_driver_ride else await db.database["pool_members"].count_documents({"pool_id": pid})
    now = _utcnow()
    pickup_geom = _geojson_point(body.pickup.lat, body.pickup.lng)

    existing = await db.database["pool_requests"].find_one({"pool_id": pid, "requester_id": user["id"]})
    if existing:
        if existing["status"] not in ("REJECTED", "CANCELLED", "EXPIRED"):
            raise HTTPException(409, "You already have an active or approved request for this pool")
        req_doc = await db.database["pool_requests"].find_one_and_update(
            {"_id": existing["_id"], "status": {"$in": ["REJECTED", "CANCELLED", "EXPIRED"]}},
            {
                "$set": {
                    "status": "PENDING",
                    "exact_pickup_geom": pickup_geom,
                    "detour_eta_mins": detour,
                    "approvals_needed": needed,
                    "approvals_count": 0,
                    "approved_by": [],
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not req_doc:
            raise HTTPException(409, "You already have an active or approved request for this pool")
    else:
        req_doc = {
            "_id": str(uuid.uuid4()),
            "pool_id": pid,
            "requester_id": user["id"],
            "status": "PENDING",
            "exact_pickup_geom": pickup_geom,
            "detour_eta_mins": detour,
            "approvals_needed": needed,
            "approvals_count": 0,
            "approved_by": [],
            "created_at": now,
            "updated_at": now,
        }
        try:
            await db.database["pool_requests"].insert_one(req_doc)
        except DuplicateKeyError:
            raise HTTPException(409, "You already have an active or approved request for this pool")

    await emit("pool.request.created", {
        "pool_id": pid,
        "request_id": req_doc["_id"],
        "requester_id": user["id"],
        "requester_name": user["full_name"],
    })
    await notify_pool(pid, "request.created", {"request_id": req_doc["_id"]})
    return {
        "id": req_doc["_id"],
        "status": req_doc["status"],
        "detour_eta_mins": float(req_doc["detour_eta_mins"]),
        "approvals_needed": req_doc["approvals_needed"],
        "approvals_count": req_doc["approvals_count"],
    }


@app.get("/pools/{pool_id}/requests")
async def list_requests(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    """Members see every request (coarse H3 location only); a requester sees only their own."""
    await get_visible_pool(pool_id, user["id"])
    pid = str(pool_id)
    is_member = await db.database["pool_members"].find_one({"pool_id": pid, "user_id": user["id"]}, {"_id": 1})
    q: dict = {"pool_id": pid}
    if not is_member:
        q["requester_id"] = user["id"]
    reqs = await db.database["pool_requests"].find(q).sort("created_at", DESCENDING).to_list(100)
    users, kycs = await _users_map([r["requester_id"] for r in reqs])
    out = []
    for r in reqs:
        u = users.get(r["requester_id"])
        if not u:
            continue
        lat, lng = _point_latlng(r["exact_pickup_geom"])
        out.append({
            **_profile_public(u, kycs.get(r["requester_id"])),
            "request_id": r["_id"],
            "status": r["status"],
            "detour_eta_mins": float(r["detour_eta_mins"]),
            "approvals_needed": r["approvals_needed"],
            "approvals_count": r["approvals_count"],
            "created_at": r["created_at"],
            "approved_by_me": user["id"] in r.get("approved_by", []),
            # exact coordinates stay hidden until mutual approval
            "pickup_h3_cell": h3.latlng_to_cell(lat, lng, settings.h3_resolution),
        })
    return out


@app.post("/pools/{pool_id}/requests/{request_id}/approve")
async def approve_request(pool_id: uuid.UUID, request_id: uuid.UUID, user: dict = Depends(current_user)):
    """Atomic seat lock: Redis SET NX PX (5s) + MongoDB conditional find_one_and_update."""
    pid = str(pool_id)
    rid = str(request_id)
    key = f"seat_lock:{pid}"
    token = uuid.uuid4().hex
    if not await db.redis.set(key, token, nx=True, px=settings.seat_lock_ttl_ms):
        raise HTTPException(409, "Seat lock contended - another approval is in progress, retry")
    joined = None
    try:
        p = await db.database["ride_pools"].find_one({"_id": pid})
        if not p:
            raise HTTPException(404, "Pool not found")
        if p.get("ride_mode") == "DRIVER_RIDE" and p["creator_id"] != user["id"]:
            raise HTTPException(403, "Only the driver can approve bookings for this ride")
        if not await db.database["pool_members"].find_one({"pool_id": pid, "user_id": user["id"]}, {"_id": 1}):
            raise HTTPException(403, "Only existing pool members can approve requests")
        req = await db.database["pool_requests"].find_one({"_id": rid, "pool_id": pid})
        if not req:
            raise HTTPException(404, "Request not found")
        if req["status"] != "PENDING":
            raise HTTPException(409, f"Request is {req['status']}")
        if req["requester_id"] == user["id"]:
            raise HTTPException(403, "You cannot approve your own request")
        if user["id"] in req.get("approved_by", []):
            raise HTTPException(409, "You already approved this request")
        if p["status"] not in OPEN_STATUSES or p["occupied_seats"] >= p["max_seats"]:
            raise HTTPException(409, "Pool is full")

        now = _utcnow()
        count = req["approvals_count"] + 1
        if count < req["approvals_needed"]:
            updated_req = await db.database["pool_requests"].find_one_and_update(
                {"_id": rid, "pool_id": pid, "status": "PENDING", "approved_by": {"$ne": user["id"]}},
                {"$inc": {"approvals_count": 1}, "$addToSet": {"approved_by": user["id"]}, "$set": {"updated_at": now}},
                return_document=ReturnDocument.AFTER,
            )
            if not updated_req:
                raise HTTPException(409, "Request state changed, retry")
            return {
                "status": "PENDING",
                "approvals_count": updated_req["approvals_count"],
                "approvals_needed": updated_req["approvals_needed"],
            }

        # Mutual consent reached: atomically claim the seat on ride_pools first.
        is_driver_ride = p.get("ride_mode") == "DRIVER_RIDE"
        old_per = p["per_seat_fare_paise"]
        occupied = p["occupied_seats"] + 1
        new_per = old_per if is_driver_ride else (p["base_cab_fare_paise"] // occupied)
        new_version = p["version"] + 1
        new_status = "LOCKED" if occupied >= p["max_seats"] else p["status"]

        updated_pool = await db.database["ride_pools"].find_one_and_update(
            {
                "_id": pid,
                "status": {"$in": OPEN_STATUSES},
                "occupied_seats": p["occupied_seats"],
                "version": p["version"],
            },
            {
                "$set": {
                    "occupied_seats": occupied,
                    "per_seat_fare_paise": new_per,
                    "status": new_status,
                    "version": new_version,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not updated_pool:
            raise HTTPException(409, "Pool is full or changed concurrently")

        await db.database["pool_requests"].update_one(
            {"_id": rid, "pool_id": pid, "status": "PENDING"},
            {
                "$set": {"status": "APPROVED", "approvals_count": count, "updated_at": now},
                "$addToSet": {"approved_by": user["id"]},
            },
        )
        try:
            await db.database["pool_members"].insert_one({
                "_id": str(uuid.uuid4()),
                "pool_id": pid,
                "user_id": req["requester_id"],
                "is_creator": False,
                "exact_pickup_geom": req["exact_pickup_geom"],
                "seat_count": 1,
                "joined_at": now,
            })
        except DuplicateKeyError:
            pass

        await Ledger.record(
            db.database, pid, req["requester_id"], "PRE_AUTH_HOLD", new_per,
            f"hold:{pid}:{req['requester_id']}",
            {"per_seat_fare_paise": new_per, "occupied_seats": occupied},
        )
        diff = 0 if is_driver_ride else (old_per - new_per)
        if diff > 0:
            others = await db.database["pool_members"].find(
                {"pool_id": pid, "user_id": {"$ne": req["requester_id"]}}, {"user_id": 1}
            ).to_list(20)
            for o in others:
                await Ledger.record(
                    db.database, pid, o["user_id"], "REFUND", diff,
                    f"adjust:{pid}:{o['user_id']}:v{new_version}",
                    {"reason": "fare re-split", "from": old_per, "to": new_per},
                )
        joined = {
            "pool_id": pid,
            "request_id": rid,
            "user_id": req["requester_id"],
            "occupied_seats": occupied,
            "per_seat_fare_paise": new_per,
            "pool_status": new_status,
        }
    finally:
        await lock_release(key, token)
    await emit("pool.member.approved", joined)
    await notify_pool(pid, "member.approved", joined)
    return {"status": "APPROVED", **joined}


@app.post("/pools/{pool_id}/requests/{request_id}/reject")
async def reject_request(pool_id: uuid.UUID, request_id: uuid.UUID, user: dict = Depends(current_user)):
    await require_member(pool_id, user["id"])
    row = await db.database["pool_requests"].find_one_and_update(
        {"_id": str(request_id), "pool_id": str(pool_id), "status": "PENDING"},
        {"$set": {"status": "REJECTED", "updated_at": _utcnow()}},
    )
    if not row:
        raise HTTPException(409, "Request is not pending")
    await notify_pool(str(pool_id), "request.rejected", {"request_id": str(request_id)})
    return {"status": "REJECTED"}


@app.post("/pools/{pool_id}/requests/{request_id}/cancel")
async def cancel_request(pool_id: uuid.UUID, request_id: uuid.UUID, user: dict = Depends(current_user)):
    row = await db.database["pool_requests"].find_one_and_update(
        {"_id": str(request_id), "pool_id": str(pool_id), "requester_id": user["id"], "status": "PENDING"},
        {"$set": {"status": "CANCELLED", "updated_at": _utcnow()}},
    )
    if not row:
        raise HTTPException(409, "No pending request of yours with that id")
    await notify_pool(str(pool_id), "request.cancelled", {"request_id": str(request_id)})
    return {"status": "CANCELLED"}


# --------------------------------------------------------------------------- lifecycle


@app.post("/pools/{pool_id}/start")
async def start_pool(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the pool creator can start the ride")
    existing = await db.database["ride_pools"].find_one({"_id": str(pool_id)}, {"ride_mode": 1})
    min_seats = 1 if existing and existing.get("ride_mode") == "DRIVER_RIDE" else 2
    row = await db.database["ride_pools"].find_one_and_update(
        {
            "_id": str(pool_id),
            "status": {"$in": ["OPEN", "PENDING_APPROVAL", "LOCKED"]},
            "occupied_seats": {"$gte": min_seats},
        },
        {"$set": {"status": "IN_PROGRESS", "updated_at": _utcnow()}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(409, f"Ride cannot be started (needs {min_seats}+ booked rider(s) and open/locked status)")
    await notify_pool(str(pool_id), "pool.started")
    return {"status": row["status"]}


@app.post("/pools/{pool_id}/complete")
async def complete_pool(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the pool creator can complete the ride")
    pid = str(pool_id)
    now = _utcnow()
    p = await db.database["ride_pools"].find_one_and_update(
        {"_id": pid, "status": "IN_PROGRESS"},
        {"$set": {"status": "COMPLETED", "updated_at": now}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not p:
        raise HTTPException(409, "Pool is not in progress")
    members = await db.database["pool_members"].find({"pool_id": pid}).to_list(20)
    fare = p["per_seat_fare_paise"]
    fee = fare * settings.platform_fee_bps // 10_000
    for mem in members:
        uid = mem["user_id"]
        if mem.get("seat_count", 1) > 0:
            await Ledger.record(
                db.database, pid, uid, "CAPTURE", fare, f"capture:{pid}:{uid}",
                {"per_seat_fare_paise": fare},
            )
            await Ledger.record(
                db.database, pid, uid, "PLATFORM_FEE", fee, f"fee:{pid}:{uid}",
                {"bps": settings.platform_fee_bps},
            )
        await db.database["users"].update_one(
            {"_id": uid},
            {"$inc": {"completed_trips": 1}, "$set": {"updated_at": now}},
        )
    await notify_pool(pid, "pool.completed")
    return {"status": "COMPLETED", "captured_per_seat_paise": fare, "platform_fee_per_seat_paise": fee}


@app.get("/driver/rides")
async def driver_rides(user: dict = Depends(current_user)):
    docs = await db.database["ride_pools"].find(
        {"creator_id": user["id"], "ride_mode": "DRIVER_RIDE"}
    ).sort("window_start", ASCENDING).to_list(100)
    out = await _pools_public_list(docs)
    for item in out:
        item["pending_requests"] = await db.database["pool_requests"].count_documents(
            {"pool_id": item["id"], "status": "PENDING"}
        )
    return out


# --------------------------------------------------------------------------- safety


@app.post("/pools/{pool_id}/sos", status_code=201, dependencies=[Depends(rate_limit("sos", 5, 60))])
async def sos(pool_id: uuid.UUID, body: SosIn = SosIn(), user: dict = Depends(current_user)):
    await require_member(pool_id, user["id"])
    pid = str(pool_id)
    token = secrets.token_urlsafe(18)
    if body.location is None:
        p = await db.database["ride_pools"].find_one({"_id": pid}, {"pickup_geom": 1})
        lat, lng = _point_latlng(p["pickup_geom"])
    else:
        lat, lng = body.location.lat, body.location.lng
    eid = str(uuid.uuid4())
    await db.database["safety_events"].insert_one({
        "_id": eid,
        "pool_id": pid,
        "triggered_by": user["id"],
        "event_type": "SOS_TRIGGERED",
        "location_geom": _geojson_point(lat, lng),
        "share_token": token,
        "resolved": False,
        "created_at": _utcnow(),
    })
    payload = {
        "pool_id": pid,
        "event_id": eid,
        "triggered_by": user["id"],
        "triggered_by_name": user["full_name"],
        "share_token": token,
        "lat": lat,
        "lng": lng,
    }
    await emit("safety.sos", payload)
    await notify_pool(pid, "safety.sos", {"share_token": token})
    return {"event_id": eid, "share_token": token, "track_url": f"/track/{token}"}


@app.get("/track/{share_token}")
async def track(share_token: str):
    """Public, token-gated live trip share returning the last real recorded coordinates."""
    ev = await db.database["safety_events"].find_one({"share_token": share_token})
    if not ev:
        raise HTTPException(404, "Unknown share token")
    p = await db.database["ride_pools"].find_one({"_id": ev["pool_id"]})
    u = await db.database["users"].find_one({"_id": ev["triggered_by"]}, {"full_name": 1})
    if not p or not u:
        raise HTTPException(404, "Unknown share token")

    loc = p.get("driver_location") or ev["location_geom"]
    clat, clng = _point_latlng(loc)
    dlat, dlng = _point_latlng(p["drop_geom"])
    return {
        "rider": u["full_name"],
        "status": p["status"],
        "resolved": ev.get("resolved", False),
        "pickup_neighborhood": p["pickup_neighborhood"],
        "drop_neighborhood": p["drop_neighborhood"],
        "destination": {"lat": dlat, "lng": dlng},
        "current": {"lat": clat, "lng": clng},
        "updated_at": _as_utc(ev["created_at"]),
    }


# --------------------------------------------------------------------------- "me" views


@app.get("/me/pools")
async def my_pools(user: dict = Depends(current_user)):
    memberships = await db.database["pool_members"].find({"user_id": user["id"]}).to_list(200)
    if not memberships:
        return []
    creator_flag = {m["pool_id"]: bool(m.get("is_creator")) for m in memberships}
    docs = await db.database["ride_pools"].find(
        {"_id": {"$in": list(creator_flag.keys())}}
    ).sort("window_start", ASCENDING).to_list(200)
    users, kycs = await _users_map([d["creator_id"] for d in docs])
    out = []
    for d in docs:
        pub = pool_public(d, users.get(d["creator_id"]), kycs.get(d["creator_id"]))
        pub["is_creator"] = creator_flag.get(d["_id"], False)
        out.append(pub)
    return out


@app.get("/me/requests")
async def my_requests(user: dict = Depends(current_user)):
    reqs = await db.database["pool_requests"].find(
        {"requester_id": user["id"]}
    ).sort("created_at", DESCENDING).to_list(200)
    pool_ids = list({r["pool_id"] for r in reqs})
    pools_cursor = db.database["ride_pools"].find(
        {"_id": {"$in": pool_ids}},
        {"pickup_neighborhood": 1, "drop_neighborhood": 1, "window_start": 1},
    )
    pools = {p["_id"]: p async for p in pools_cursor}
    out = []
    for r in reqs:
        p = pools.get(r["pool_id"], {})
        out.append({
            "request_id": r["_id"],
            "pool_id": r["pool_id"],
            "status": r["status"],
            "approvals_count": r["approvals_count"],
            "approvals_needed": r["approvals_needed"],
            "detour_eta_mins": float(r["detour_eta_mins"]),
            "pickup_neighborhood": p.get("pickup_neighborhood"),
            "drop_neighborhood": p.get("drop_neighborhood"),
            "window_start": p.get("window_start"),
        })
    return out


@app.get("/me/ledger")
async def my_ledger(user: dict = Depends(current_user)):
    rows = await db.database["ledger_transactions"].find(
        {"user_id": user["id"]}
    ).sort("created_at", DESCENDING).limit(200).to_list(200)
    return [
        {
            "id": r["_id"],
            "pool_id": r["pool_id"],
            "tx_type": r["tx_type"],
            "amount_paise": r["amount_paise"],
            "idempotency_key": r["idempotency_key"],
            "metadata": r.get("metadata", {}),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


# --------------------------------------------------------------------------- websocket chat & history


def _serialize_chat_doc(h: dict, users: dict[str, dict]) -> dict:
    if h.get("kind") == "system" or h.get("sender_id") == "system":
        return {
            "type": "system",
            "id": h["_id"],
            "event": h.get("event", "info"),
            "body": h["body"],
            "created_at": _as_utc(h["created_at"]).isoformat(),
        }
    return {
        "type": "message",
        "id": h["_id"],
        "sender_id": h["sender_id"],
        "sender_name": users.get(h["sender_id"], {}).get("full_name", "Unknown"),
        "body": h["body"],
        "created_at": _as_utc(h["created_at"]).isoformat(),
    }


async def _load_chat_history(pool_id: str, limit: int = 60, before: Optional[datetime] = None) -> tuple[list[dict], bool]:
    query: dict = {"pool_id": pool_id}
    if before is not None:
        query["created_at"] = {"$lt": _as_utc(before)}
    docs = await db.database["chat_messages"].find(query).sort("created_at", DESCENDING).limit(limit + 1).to_list(limit + 1)
    has_more = len(docs) > limit
    if has_more:
        docs = docs[:limit]
    docs.reverse()
    sender_ids = [d["sender_id"] for d in docs if d.get("sender_id") and d.get("sender_id") != "system"]
    users, _ = await _users_map(sender_ids)
    return [_serialize_chat_doc(d, users) for d in docs], has_more


async def _load_read_receipts(pool_id: str) -> dict[str, dict]:
    rows = await db.database["chat_reads"].find({"pool_id": pool_id}).to_list(50)
    return {
        r["user_id"]: {
            "last_message_id": r.get("last_message_id"),
            "read_at": _as_utc(r["read_at"]).isoformat() if r.get("read_at") else None,
        }
        for r in rows
    }


@app.get("/pools/{pool_id}/messages")
async def list_chat_messages(
    pool_id: uuid.UUID,
    before: Optional[datetime] = None,
    limit: int = Query(50, ge=1, le=100),
    user: dict = Depends(current_user),
):
    await require_member(pool_id, user["id"])
    pid = str(pool_id)
    messages, has_more = await _load_chat_history(pid, limit=limit, before=before)
    return {"messages": messages, "has_more": has_more}


@app.websocket("/ws/pools/{pool_id}/chat")
async def chat_ws(ws: WebSocket, pool_id: uuid.UUID, token: str = Query(...)):
    try:
        uid = str(uuid.UUID(decode_token(token)))
    except Exception:
        await ws.close(code=4401, reason="Invalid or expired token")
        return
    pid = str(pool_id)
    user = await db.database["users"].find_one({"_id": uid}, {"full_name": 1, "is_blocked": 1})
    is_member = (
        user
        and not user.get("is_blocked")
        and await db.database["pool_members"].find_one({"pool_id": pid, "user_id": uid}, {"_id": 1})
    )
    if not is_member:
        await ws.close(code=4403, reason="Pool membership required")
        return

    await ws.accept()
    channel = hub.channel(pid)

    # Subscribe BEFORE loading history so zero messages published during connect are lost.
    pubsub = db.redis.pubsub()
    await pubsub.subscribe(channel)
    conn = await hub.register(pid, ws, uid, user["full_name"])

    async def safe_send(payload: dict) -> bool:
        try:
            await ws.send_text(json.dumps(payload, default=str))
            return True
        except Exception:
            return False

    try:
        messages, has_more = await _load_chat_history(pid, limit=60)
        read_receipts = await _load_read_receipts(pid)
        await safe_send({
            "type": "history",
            "messages": messages,
            "has_more": has_more,
            "read_receipts": read_receipts,
            "online": hub.online_users(pid),
        })

        async def pump():
            try:
                async for msg in pubsub.listen():
                    if msg.get("type") == "message":
                        data = msg.get("data")
                        if isinstance(data, bytes):
                            data = data.decode("utf-8", "ignore")
                        await ws.send_text(data)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.debug("ws pump ended pool=%s user=%s: %s", pid, uid, exc)

        task = asyncio.create_task(pump())
        try:
            while True:
                raw = await ws.receive_text()
                frame_type = "message"
                payload: dict = {}
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict):
                        payload = parsed
                        frame_type = str(parsed.get("type") or "message")
                    else:
                        payload = {"body": str(parsed)}
                except (ValueError, TypeError):
                    payload = {"body": raw}

                if frame_type == "ping":
                    await safe_send({"type": "pong", "ts": _utcnow().isoformat()})
                    continue

                if frame_type == "typing":
                    is_typing = bool(payload.get("is_typing"))
                    await hub.publish(pid, {
                        "type": "typing",
                        "user_id": uid,
                        "user_name": user["full_name"],
                        "is_typing": is_typing,
                    })
                    continue

                if frame_type == "read":
                    last_id = str(payload.get("last_message_id") or "").strip()
                    if not last_id:
                        continue
                    now = _utcnow()
                    await db.database["chat_reads"].update_one(
                        {"pool_id": pid, "user_id": uid},
                        {"$set": {"last_message_id": last_id, "read_at": now}},
                        upsert=True,
                    )
                    await hub.publish(pid, {
                        "type": "read",
                        "user_id": uid,
                        "last_message_id": last_id,
                        "read_at": now.isoformat(),
                    })
                    continue

                if frame_type != "message":
                    await safe_send({
                        "type": "error",
                        "code": "unsupported_type",
                        "message": f"Unsupported frame type: {frame_type}",
                    })
                    continue

                raw_body = str(payload.get("body") or "").strip()
                client_id = str(payload.get("client_id") or "").strip() or None
                if not raw_body:
                    continue
                if len(raw_body) > 2000:
                    await safe_send({
                        "type": "error",
                        "code": "message_too_long",
                        "client_id": client_id,
                        "message": "Message exceeds 2,000 characters",
                    })
                    continue

                mid = str(uuid.uuid4())
                now = _utcnow()
                await db.database["chat_messages"].insert_one({
                    "_id": mid,
                    "pool_id": pid,
                    "sender_id": uid,
                    "kind": "message",
                    "body": raw_body,
                    "created_at": now,
                })
                await db.database["chat_reads"].update_one(
                    {"pool_id": pid, "user_id": uid},
                    {"$set": {"last_message_id": mid, "read_at": now}},
                    upsert=True,
                )
                await hub.publish(pid, {
                    "type": "message",
                    "id": mid,
                    "client_id": client_id,
                    "sender_id": uid,
                    "sender_name": user["full_name"],
                    "body": raw_body,
                    "created_at": now.isoformat(),
                })
        except WebSocketDisconnect:
            pass
        finally:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
    finally:
        await hub.unregister(pid, conn)
        try:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()
        except Exception:
            pass
