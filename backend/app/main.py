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
from .events import emit
from .providers import (
    MAX_DETOUR_MINS,
    MockFlightProvider,
    MockKycProvider,
    MockRoutingProvider as Routing,
    MockUpiLedgerProvider as Ledger,
)
from .security import create_token, decode_token, hash_password, mask_phone, verify_password

log = logging.getLogger("coride.api")
logging.basicConfig(level=logging.INFO)

PoolType = Literal["AIRPORT_DROP", "AIRPORT_PICKUP", "CITY_CORRIDOR", "OUTSTATION"]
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
    from .seed import run_seed

    await run_seed()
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
    return u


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
    return {
        "id": doc["_id"],
        "creator_id": doc["creator_id"],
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
        "version": doc.get("version", 1),
        "creator_name": creator["full_name"] if creator else "Unknown",
        "creator_org": creator.get("org_badge") if creator else None,
        "creator_rating": float(creator.get("avg_rating", 5.0)) if creator else 5.0,
        "creator_kyc_verified": bool(creator_kyc and creator_kyc.get("status") == "VERIFIED"),
        "projected_per_seat_paise": (
            doc["base_cab_fare_paise"] // (doc["occupied_seats"] + 1) if free else None
        ),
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


class KycIn(BaseModel):
    gender: Literal["FEMALE", "MALE", "OTHER"]
    document_token: Optional[str] = Field(default=None, max_length=256)


class LatLng(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class PoolCreateIn(BaseModel):
    pool_type: PoolType
    gender_policy: GenderPolicy = "OPEN"
    pickup_neighborhood: str = Field(min_length=1, max_length=120)
    drop_neighborhood: str = Field(min_length=1, max_length=120)
    pickup: LatLng
    drop: LatLng
    window_start: datetime
    window_end: datetime
    flight_number: Optional[str] = Field(default=None, max_length=12)
    max_seats: int = Field(ge=2, le=6)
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


@app.post("/auth/register", status_code=201)
async def register(body: RegisterIn):
    email = body.email.lower()
    now = _utcnow()
    uid = str(uuid.uuid4())
    try:
        await db.database["users"].insert_one({
            "_id": uid,
            "email": email,
            "password_hash": hash_password(body.password),
            "full_name": body.full_name,
            "phone_masked": mask_phone(body.phone),
            "bio": body.bio,
            "org_badge": body.org_badge,
            "avatar_url": None,
            "avg_rating": 5.0,
            "completed_trips": 0,
            "created_at": now,
            "updated_at": now,
        })
    except DuplicateKeyError:
        raise HTTPException(409, "Email already registered")
    return {"access_token": create_token(uid), "token_type": "bearer"}


@app.post("/auth/login")
async def login(body: LoginIn):
    row = await db.database["users"].find_one({"email": body.email.lower()}, {"_id": 1, "password_hash": 1})
    if not row or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Invalid credentials")
    return {"access_token": create_token(row["_id"]), "token_type": "bearer"}


@app.get("/me")
async def me(user: dict = Depends(current_user)):
    return own_profile(user)


@app.post("/kyc/verify")
async def kyc_verify(body: KycIn, user: dict = Depends(current_user)):
    res = await MockKycProvider.verify(db.database, user["id"], body.gender, body.document_token or "")
    return {"status": res["status"], "verified_gender": res["verified_gender"]}


@app.get("/flights/{flight_number}")
async def flight_lookup(flight_number: str):
    info = MockFlightProvider.lookup(flight_number)
    if not info:
        raise HTTPException(404, "Unknown flight (try 6E-214, AI-505, UK-812)")
    return info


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


@app.post("/pools", status_code=201)
async def create_pool(body: PoolCreateIn, user: dict = Depends(current_user)):
    ws = _as_utc(body.window_start)
    we = _as_utc(body.window_end)
    if we <= ws:
        raise HTTPException(422, "window_end must be after window_start")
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
    per_seat = body.base_cab_fare_paise // 1
    now = _utcnow()
    pid = str(uuid.uuid4())

    doc = {
        "_id": pid,
        "creator_id": user["id"],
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
        "occupied_seats": 1,
        "base_cab_fare_paise": body.base_cab_fare_paise,
        "per_seat_fare_paise": per_seat,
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
        "seat_count": 1,
        "joined_at": now,
    })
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


@app.post("/pools/{pool_id}/requests", status_code=201)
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
    needed = await db.database["pool_members"].count_documents({"pool_id": pid})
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
        old_per = p["per_seat_fare_paise"]
        occupied = p["occupied_seats"] + 1
        new_per = p["base_cab_fare_paise"] // occupied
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
        diff = old_per - new_per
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
    return {"status": "REJECTED"}


@app.post("/pools/{pool_id}/requests/{request_id}/cancel")
async def cancel_request(pool_id: uuid.UUID, request_id: uuid.UUID, user: dict = Depends(current_user)):
    row = await db.database["pool_requests"].find_one_and_update(
        {"_id": str(request_id), "pool_id": str(pool_id), "requester_id": user["id"], "status": "PENDING"},
        {"$set": {"status": "CANCELLED", "updated_at": _utcnow()}},
    )
    if not row:
        raise HTTPException(409, "No pending request of yours with that id")
    return {"status": "CANCELLED"}


# --------------------------------------------------------------------------- flights, lifecycle


@app.post("/pools/{pool_id}/flight-delay")
async def flight_delay(pool_id: uuid.UUID, body: FlightDelayIn, user: dict = Depends(current_user)):
    await require_member(pool_id, user["id"])
    pid = str(pool_id)
    p = await db.database["ride_pools"].find_one({"_id": pid})
    if not p or not p.get("flight_number"):
        raise HTTPException(400, "This pool has no flight number")
    new_delay = (
        body.delay_mins
        if body.delay_mins is not None
        else MockFlightProvider.simulate_delay(p.get("flight_delay_mins", 0))
    )
    shift = timedelta(minutes=new_delay - p.get("flight_delay_mins", 0))
    new_ws = p["window_start"] + shift
    new_we = p["window_end"] + shift
    await db.database["ride_pools"].update_one(
        {"_id": pid},
        {
            "$set": {
                "flight_delay_mins": new_delay,
                "window_start": new_ws,
                "window_end": new_we,
                "updated_at": _utcnow(),
            },
            "$inc": {"version": 1},
        },
    )
    result = {
        "pool_id": pid,
        "flight_number": p["flight_number"],
        "window_start": new_ws,
        "window_end": new_we,
        "flight_delay_mins": new_delay,
    }
    await emit("flight.delayed", result)
    return result


@app.post("/pools/{pool_id}/start")
async def start_pool(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the pool creator can start the ride")
    row = await db.database["ride_pools"].find_one_and_update(
        {
            "_id": str(pool_id),
            "status": {"$in": ["OPEN", "PENDING_APPROVAL", "LOCKED"]},
            "occupied_seats": {"$gte": 2},
        },
        {"$set": {"status": "IN_PROGRESS", "updated_at": _utcnow()}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(409, "Pool cannot be started (needs 2+ riders and an open/locked status)")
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
    members = await db.database["pool_members"].find({"pool_id": pid}, {"user_id": 1}).to_list(20)
    fare = p["per_seat_fare_paise"]
    fee = fare * settings.platform_fee_bps // 10_000
    for mem in members:
        uid = mem["user_id"]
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
    return {"status": "COMPLETED", "captured_per_seat_paise": fare, "platform_fee_per_seat_paise": fee}


# --------------------------------------------------------------------------- safety


@app.post("/pools/{pool_id}/sos", status_code=201)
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
    return {"event_id": eid, "share_token": token, "track_url": f"/track/{token}"}


@app.get("/track/{share_token}")
async def track(share_token: str):
    """Public, token-gated mock live GPS: a simulated cab moving pickup -> drop (loops every 3 min)."""
    ev = await db.database["safety_events"].find_one({"share_token": share_token})
    if not ev:
        raise HTTPException(404, "Unknown share token")
    p = await db.database["ride_pools"].find_one({"_id": ev["pool_id"]})
    u = await db.database["users"].find_one({"_id": ev["triggered_by"]}, {"full_name": 1})
    if not p or not u:
        raise HTTPException(404, "Unknown share token")

    elat, elng = _point_latlng(ev["location_geom"])
    dlat, dlng = _point_latlng(p["drop_geom"])
    period = 180.0
    elapsed = (_utcnow() - _as_utc(ev["created_at"])).total_seconds()
    lat, lng = Routing.interpolate((elat, elng), (dlat, dlng), (elapsed % period) / period)
    return {
        "rider": u["full_name"],
        "status": p["status"],
        "resolved": ev.get("resolved", False),
        "pickup_neighborhood": p["pickup_neighborhood"],
        "drop_neighborhood": p["drop_neighborhood"],
        "destination": {"lat": dlat, "lng": dlng},
        "current": {"lat": lat, "lng": lng},
        "updated_at": _utcnow(),
        "mock": True,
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


# --------------------------------------------------------------------------- websocket chat


@app.websocket("/ws/pools/{pool_id}/chat")
async def chat_ws(ws: WebSocket, pool_id: uuid.UUID, token: str = Query(...)):
    try:
        uid = str(uuid.UUID(decode_token(token)))
    except Exception:
        await ws.close(code=4401)
        return
    pid = str(pool_id)
    user = await db.database["users"].find_one({"_id": uid}, {"full_name": 1})
    is_member = user and await db.database["pool_members"].find_one(
        {"pool_id": pid, "user_id": uid}, {"_id": 1}
    )
    if not is_member:
        await ws.close(code=4403)
        return
    await ws.accept()
    channel = f"chat:{pid}"
    history = await db.database["chat_messages"].find(
        {"pool_id": pid}
    ).sort("created_at", DESCENDING).limit(50).to_list(50)
    history.reverse()
    users, _ = await _users_map([h["sender_id"] for h in history])
    await ws.send_text(json.dumps({
        "type": "history",
        "messages": [
            {
                "id": h["_id"],
                "sender_id": h["sender_id"],
                "sender_name": users.get(h["sender_id"], {}).get("full_name", "Unknown"),
                "body": h["body"],
                "created_at": _as_utc(h["created_at"]).isoformat(),
            }
            for h in history
        ],
    }))
    pubsub = db.redis.pubsub()
    await pubsub.subscribe(channel)

    async def pump():
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                await ws.send_text(msg["data"])

    task = asyncio.create_task(pump())
    try:
        while True:
            raw = await ws.receive_text()
            try:
                body = json.loads(raw).get("body", "")
            except (ValueError, AttributeError):
                body = raw
            body = str(body).strip()[:2000]
            if not body:
                continue
            mid = str(uuid.uuid4())
            now = _utcnow()
            await db.database["chat_messages"].insert_one({
                "_id": mid,
                "pool_id": pid,
                "sender_id": uid,
                "body": body,
                "created_at": now,
            })
            await db.redis.publish(channel, json.dumps({
                "type": "message",
                "id": mid,
                "sender_id": uid,
                "sender_name": user["full_name"],
                "body": body,
                "created_at": now.isoformat(),
            }))
    except WebSocketDisconnect:
        pass
    finally:
        task.cancel()
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()
