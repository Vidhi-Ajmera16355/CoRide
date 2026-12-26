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
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from . import db
from .config import settings
from .events import announce, emit, notify_pool
from .providers import (
    MAX_DETOUR_MINS,
    KycService,
    PaymentDueService as Dues,
    RoutingMath as Routing,
)
from .rate_limit import rate_limit
from .security import (
    create_access_token,
    decode_access_claims,
    decrypt_phone,
    encrypt_phone,
    hash_password,
    hash_token,
    mask_phone,
    new_refresh_token,
    verify_password,
)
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


async def _audit_existing_admins() -> None:
    """Ensure no non-Google or non-allowlisted account retains ADMIN privileges."""
    if db.database is None:
        return
    admins = await db.database["users"].find({"role": "ADMIN"}).to_list(100)
    for a in admins:
        email = (a.get("email") or "").lower()
        if not a.get("google_sub") or email not in settings.admin_emails:
            await db.database["users"].update_one(
                {"_id": a["_id"]},
                {"$set": {"role": "USER", "updated_at": _utcnow()}},
            )
            log.warning("security audit: demoted unverified/non-allowlisted admin %s", email)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    await db.ensure_schema()
    await _audit_existing_admins()
    yield
    await db.close()


app = FastAPI(title="CoRide API", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --------------------------------------------------------------------------- cookies & auth helpers

bearer = HTTPBearer(auto_error=False)
ACCESS_COOKIE = "coride_access"
REFRESH_COOKIE = "coride_refresh"
CSRF_COOKIE = "coride_csrf"


def _set_auth_cookies(response: Response, access_tok: str, refresh_tok: str) -> str:
    csrf_tok = secrets.token_urlsafe(24)
    common = dict(
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )
    response.set_cookie(
        ACCESS_COOKIE, access_tok, httponly=True, max_age=settings.access_expiry_minutes * 60, **common
    )
    response.set_cookie(
        REFRESH_COOKIE, refresh_tok, httponly=True, max_age=settings.refresh_expiry_days * 86400, **common
    )
    response.set_cookie(
        CSRF_COOKIE, csrf_tok, httponly=False, max_age=settings.refresh_expiry_days * 86400, **common
    )
    return csrf_tok


def _clear_auth_cookies(response: Response) -> None:
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path="/")


def _verify_csrf(request: Request, csrf_cookie: Optional[str], csrf_header: Optional[str]) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
        raise HTTPException(403, "CSRF validation failed")


async def _create_session(user_id: str, auth_method: str) -> tuple[str, str]:
    sid = str(uuid.uuid4())
    refresh_raw = new_refresh_token()
    now = _utcnow()
    await db.database["user_sessions"].insert_one({
        "_id": sid,
        "user_id": str(user_id),
        "token_hash": hash_token(refresh_raw),
        "auth_method": auth_method,
        "revoked": False,
        "expires_at": now + timedelta(days=settings.refresh_expiry_days),
        "created_at": now,
    })
    access_tok = create_access_token(str(user_id), session_id=sid, auth_method=auth_method)
    return access_tok, refresh_raw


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
        "has_phone": bool(u.get("phone_encrypted")),
        "needs_phone": not bool(u.get("phone_encrypted")),
        "bio": u.get("bio"),
        "org_badge": u.get("org_badge"),
        "city": u.get("city"),
        "emergency_contact": u.get("emergency_contact"),
        "upi_id": u.get("upi_id"),
        "avatar_url": u.get("avatar_url"),
        "avg_rating": float(u.get("avg_rating", 5.0)),
        "completed_trips": int(u.get("completed_trips", 0)),
        "role_mode": u.get("role_mode", "PASSENGER"),
        "vehicle": u.get("vehicle"),
        "role": u.get("role", "USER"),
        "google_linked": bool(u.get("google_sub")),
        "password_disabled": bool(u.get("password_disabled", False)),
        "is_blocked": bool(u.get("is_blocked", False)),
        "kyc_status": k["status"] if k else None,
        "verified_gender": k.get("verified_gender") if k else None,
    }


async def current_user(
    request: Request,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    access_cookie: Optional[str] = Cookie(default=None, alias=ACCESS_COOKIE),
    csrf_cookie: Optional[str] = Cookie(default=None, alias=CSRF_COOKIE),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> dict:
    token = creds.credentials if creds else access_cookie
    if not token:
        raise HTTPException(401, "Not authenticated")
    # Enforce CSRF when authenticating via browser cookies
    if not creds and access_cookie:
        _verify_csrf(request, csrf_cookie, x_csrf_token)
    try:
        claims = decode_access_claims(token)
        uid = str(uuid.UUID(claims["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(401, "Invalid or expired token")

    sid = claims.get("sid")
    if sid:
        sess = await db.database["user_sessions"].find_one({"_id": sid, "user_id": uid})
        if not sess or sess.get("revoked") or _as_utc(sess["expires_at"]) < _utcnow():
            raise HTTPException(401, "Session expired or revoked")

    u = await _user_with_kyc(uid)
    if not u:
        raise HTTPException(401, "Unknown user")
    if u.get("is_blocked"):
        raise HTTPException(403, "Account suspended")
    u["_auth_method"] = claims.get("am", "password")
    u["_sid"] = sid
    return u


async def require_admin(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "ADMIN":
        raise HTTPException(403, "Admin privileges required")
    if not user.get("google_linked") or user["email"] not in settings.admin_emails:
        raise HTTPException(403, "Admin access requires an allowlisted Google-verified account")
    if user.get("_auth_method") != "google":
        raise HTTPException(403, "Admin actions require signing in via Google")
    return user


def own_profile(u: dict) -> dict:
    cleaned = {k: v for k, v in u.items() if not k.startswith("_")}
    return {**cleaned, "kyc_verified": u["kyc_status"] == "VERIFIED"}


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
        "fare_locked": bool(doc.get("fare_locked", False)),
        "pickup_neighborhood": doc["pickup_neighborhood"],
        "drop_neighborhood": doc["drop_neighborhood"],
        "pickup_h3_cell": doc["pickup_h3_cell"],
        "drop_h3_cell": doc["drop_h3_cell"],
        "window_start": doc["window_start"],
        "window_end": doc["window_end"],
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


def _profile_public(u: dict, k: Optional[dict], reveal_phone: bool = False) -> dict:
    phone = decrypt_phone(u.get("phone_encrypted")) if reveal_phone else None
    return {
        "user_id": u["_id"],
        "full_name": u["full_name"],
        "phone_masked": u.get("phone_masked"),
        "phone": phone,
        "bio": u.get("bio"),
        "org_badge": u.get("org_badge"),
        "city": u.get("city"),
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


async def _expire_stale_pools() -> None:
    """Expire unstarted rides whose window has already passed."""
    now = _utcnow()
    stale = await db.database["ride_pools"].find(
        {"status": {"$in": OPEN_STATUSES}, "window_end": {"$lt": now}},
        {"_id": 1},
    ).to_list(100)
    if not stale:
        return
    ids = [s["_id"] for s in stale]
    await db.database["ride_pools"].update_many(
        {"_id": {"$in": ids}},
        {"$set": {"status": "CANCELLED", "updated_at": now}},
    )
    await db.database["pool_requests"].update_many(
        {"pool_id": {"$in": ids}, "status": "PENDING"},
        {"$set": {"status": "EXPIRED", "updated_at": now}},
    )


async def _has_overlapping_ride(user_id: str, ws: datetime, we: datetime, exclude_pool_id: Optional[str] = None) -> bool:
    memberships = await db.database["pool_members"].find({"user_id": str(user_id)}, {"pool_id": 1}).to_list(100)
    pids = [m["pool_id"] for m in memberships if m["pool_id"] != exclude_pool_id]
    if not pids:
        return False
    other = await db.database["ride_pools"].find_one({
        "_id": {"$in": pids},
        "status": {"$in": ["OPEN", "PENDING_APPROVAL", "LOCKED", "IN_PROGRESS"]},
        "window_start": {"$lt": we},
        "window_end": {"$gt": ws},
    }, {"_id": 1})
    return other is not None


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


class GoogleAuthIn(BaseModel):
    credential: str = Field(min_length=20)
    link_password: Optional[str] = Field(default=None, max_length=128)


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
    emergency_contact: Optional[str] = Field(default=None, max_length=80)
    upi_id: Optional[str] = Field(default=None, max_length=80)
    role_mode: Optional[RoleMode] = None
    vehicle: Optional[VehicleIn] = None


class BlockUserIn(BaseModel):
    blocked: bool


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


class MarkPaidIn(BaseModel):
    method: Literal["UPI", "CASH"]
    reference: Optional[str] = Field(default=None, max_length=80)


class ConfirmPaymentIn(BaseModel):
    method: Optional[Literal["UPI", "CASH"]] = None


class RatingIn(BaseModel):
    ratee_id: uuid.UUID
    score: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=400)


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
async def register(body: RegisterIn, response: Response):
    email = body.email.lower()
    now = _utcnow()
    uid = str(uuid.uuid4())
    try:
        await db.database["users"].insert_one({
            "_id": uid,
            "email": email,
            "password_hash": hash_password(body.password),
            "password_disabled": False,
            "google_sub": None,
            "full_name": body.full_name.strip(),
            "phone_masked": mask_phone(body.phone),
            "phone_encrypted": encrypt_phone(body.phone),
            "bio": body.bio,
            "org_badge": body.org_badge,
            "city": None,
            "emergency_contact": None,
            "upi_id": None,
            "avatar_url": None,
            "avg_rating": 5.0,
            "rating_count": 0,
            "completed_trips": 0,
            "role_mode": "PASSENGER",
            "vehicle": None,
            "role": "USER",  # Admin is never granted via password registration
            "is_blocked": False,
            "created_at": now,
            "updated_at": now,
        })
    except DuplicateKeyError:
        raise HTTPException(409, "Email already registered")
    access_tok, refresh_tok = await _create_session(uid, "password")
    csrf_tok = _set_auth_cookies(response, access_tok, refresh_tok)
    return {"access_token": access_tok, "token_type": "bearer", "csrf_token": csrf_tok}


@app.post("/auth/login", dependencies=[Depends(rate_limit("auth_login", 15, 60))])
async def login(body: LoginIn, response: Response):
    email = body.email.lower()
    row = await db.database["users"].find_one(
        {"email": email}, {"_id": 1, "password_hash": 1, "password_disabled": 1, "is_blocked": 1}
    )
    if not row:
        raise HTTPException(401, "Invalid credentials")
    if row.get("is_blocked"):
        raise HTTPException(403, "Account suspended")
    if row.get("password_disabled") or not row.get("password_hash"):
        raise HTTPException(403, "Password sign-in is disabled for this account; use Google Sign-In")
    if not verify_password(body.password, row["password_hash"]):
        raise HTTPException(401, "Invalid credentials")
    access_tok, refresh_tok = await _create_session(row["_id"], "password")
    csrf_tok = _set_auth_cookies(response, access_tok, refresh_tok)
    return {"access_token": access_tok, "token_type": "bearer", "csrf_token": csrf_tok}


def _verify_google_credential(credential: str) -> dict:
    if not settings.google_client_id:
        raise HTTPException(503, "Google Sign-In is not configured on this server")
    try:
        info = google_id_token.verify_oauth2_token(
            credential, google_requests.Request(), settings.google_client_id
        )
    except Exception as exc:
        raise HTTPException(401, f"Invalid Google ID token: {exc}")
    if not info.get("email_verified") or not info.get("sub") or not info.get("email"):
        raise HTTPException(401, "Google account email is not verified")
    return info


@app.post("/auth/google", dependencies=[Depends(rate_limit("auth_google", 15, 60))])
async def google_login(body: GoogleAuthIn, response: Response):
    info = _verify_google_credential(body.credential)
    sub = str(info["sub"])
    email = str(info["email"]).lower()
    full_name = str(info.get("name") or email.split("@")[0]).strip()
    avatar_url = info.get("picture")
    is_trusted_google_domain = email.endswith("@gmail.com") or bool(info.get("hd"))
    now = _utcnow()

    user = await db.database["users"].find_one({"google_sub": sub})
    if not user:
        existing_by_email = await db.database["users"].find_one({"email": email})
        if existing_by_email:
            if existing_by_email.get("is_blocked"):
                raise HTTPException(403, "Account suspended")
            if existing_by_email.get("password_hash") and not is_trusted_google_domain:
                if not body.link_password:
                    raise HTTPException(
                        409,
                        {
                            "code": "LINK_PASSWORD_REQUIRED",
                            "message": "Enter your existing password to safely link this Google account",
                        },
                    )
                if not verify_password(body.link_password, existing_by_email["password_hash"]):
                    raise HTTPException(401, "Incorrect password for account linking")

            # Safe auto-link or password-verified link: disable old password & revoke old sessions
            await db.database["users"].update_one(
                {"_id": existing_by_email["_id"]},
                {
                    "$set": {
                        "google_sub": sub,
                        "password_hash": None,
                        "password_disabled": True,
                        "avatar_url": existing_by_email.get("avatar_url") or avatar_url,
                        "updated_at": now,
                    }
                },
            )
            await db.database["user_sessions"].update_many(
                {"user_id": existing_by_email["_id"], "revoked": False},
                {"$set": {"revoked": True}},
            )
            user = await db.database["users"].find_one({"_id": existing_by_email["_id"]})
        else:
            uid = str(uuid.uuid4())
            role = "ADMIN" if email in settings.admin_emails else "USER"
            doc = {
                "_id": uid,
                "email": email,
                "google_sub": sub,
                "password_hash": None,
                "password_disabled": True,
                "full_name": full_name,
                "phone_masked": None,
                "phone_encrypted": None,
                "bio": None,
                "org_badge": info.get("hd"),
                "city": None,
                "emergency_contact": None,
                "upi_id": None,
                "avatar_url": avatar_url,
                "avg_rating": 5.0,
                "rating_count": 0,
                "completed_trips": 0,
                "role_mode": "PASSENGER",
                "vehicle": None,
                "role": role,
                "is_blocked": False,
                "created_at": now,
                "updated_at": now,
            }
            await db.database["users"].insert_one(doc)
            user = doc

    if user.get("is_blocked"):
        raise HTTPException(403, "Account suspended")

    # Promote to ADMIN only via verified Google Sign-In + allowlist
    if email in settings.admin_emails and user.get("role") != "ADMIN":
        await db.database["users"].update_one({"_id": user["_id"]}, {"$set": {"role": "ADMIN", "updated_at": now}})

    access_tok, refresh_tok = await _create_session(user["_id"], "google")
    csrf_tok = _set_auth_cookies(response, access_tok, refresh_tok)
    return {
        "access_token": access_tok,
        "token_type": "bearer",
        "csrf_token": csrf_tok,
        "needs_phone": not bool(user.get("phone_encrypted")),
    }


@app.post("/auth/refresh", dependencies=[Depends(rate_limit("auth_refresh", 30, 60))])
async def refresh_session(
    request: Request,
    response: Response,
    refresh_cookie: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE),
    csrf_cookie: Optional[str] = Cookie(default=None, alias=CSRF_COOKIE),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
):
    _verify_csrf(request, csrf_cookie, x_csrf_token)
    if not refresh_cookie:
        raise HTTPException(401, "Missing refresh token")
    sess = await db.database["user_sessions"].find_one({"token_hash": hash_token(refresh_cookie)})
    if not sess or sess.get("revoked") or _as_utc(sess["expires_at"]) < _utcnow():
        _clear_auth_cookies(response)
        raise HTTPException(401, "Refresh session expired")
    user = await db.database["users"].find_one({"_id": sess["user_id"]}, {"is_blocked": 1})
    if not user or user.get("is_blocked"):
        _clear_auth_cookies(response)
        raise HTTPException(403, "Account suspended")

    await db.database["user_sessions"].update_one({"_id": sess["_id"]}, {"$set": {"revoked": True}})
    access_tok, new_refresh = await _create_session(sess["user_id"], sess.get("auth_method", "password"))
    csrf_tok = _set_auth_cookies(response, access_tok, new_refresh)
    return {"access_token": access_tok, "token_type": "bearer", "csrf_token": csrf_tok}


@app.post("/auth/logout")
async def logout(
    request: Request,
    response: Response,
    refresh_cookie: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE),
    csrf_cookie: Optional[str] = Cookie(default=None, alias=CSRF_COOKIE),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
):
    if refresh_cookie:
        _verify_csrf(request, csrf_cookie, x_csrf_token)
        await db.database["user_sessions"].update_one(
            {"token_hash": hash_token(refresh_cookie)},
            {"$set": {"revoked": True}},
        )
    _clear_auth_cookies(response)
    return {"ok": True}


@app.post("/auth/ws-ticket", dependencies=[Depends(rate_limit("ws_ticket", 40, 60))])
async def create_ws_ticket(user: dict = Depends(current_user)):
    """Short-lived single-use opaque ticket so JWT never appears in WebSocket URLs."""
    ticket = secrets.token_urlsafe(32)
    await db.redis.set(f"ws_ticket:{ticket}", user["id"], ex=30)
    return {"ticket": ticket, "expires_in": 30}


@app.get("/me")
async def me(user: dict = Depends(current_user)):
    return own_profile(user)


@app.patch("/me")
async def update_me(body: ProfileUpdateIn, user: dict = Depends(current_user)):
    updates: dict = {"updated_at": _utcnow()}
    if body.full_name is not None:
        updates["full_name"] = body.full_name.strip()
    if body.phone is not None:
        cleaned_phone = body.phone.strip()
        if cleaned_phone:
            digits = "".join(ch for ch in cleaned_phone if ch.isdigit())
            if len(digits) < 8:
                raise HTTPException(422, "Enter a valid phone number")
            updates["phone_masked"] = mask_phone(cleaned_phone)
            updates["phone_encrypted"] = encrypt_phone(cleaned_phone)
    if body.bio is not None:
        updates["bio"] = body.bio.strip() or None
    if body.org_badge is not None:
        updates["org_badge"] = body.org_badge.strip() or None
    if body.city is not None:
        updates["city"] = body.city.strip() or None
    if body.emergency_contact is not None:
        updates["emergency_contact"] = body.emergency_contact.strip() or None
    if body.upi_id is not None:
        upi = body.upi_id.strip()
        if upi and "@" not in upi:
            raise HTTPException(422, "Enter a valid UPI ID (e.g. name@okaxis)")
        updates["upi_id"] = upi or None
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


# --------------------------------------------------------------------------- admin


@app.get("/admin/stats")
async def admin_stats(admin: dict = Depends(require_admin)):
    return {
        "total_users": await db.database["users"].count_documents({}),
        "blocked_users": await db.database["users"].count_documents({"is_blocked": True}),
        "pending_kyc": await db.database["kyc_verifications"].count_documents({"status": "PENDING"}),
        "active_rides": await db.database["ride_pools"].count_documents(
            {"status": {"$in": ["OPEN", "PENDING_APPROVAL", "LOCKED", "IN_PROGRESS"]}}
        ),
    }


@app.get("/admin/kyc/pending")
async def admin_pending_kyc(admin: dict = Depends(require_admin)):
    docs = await db.database["kyc_verifications"].find({"status": "PENDING"}).sort("submitted_at", ASCENDING).to_list(100)
    users, _ = await _users_map([d["user_id"] for d in docs])
    return [
        {
            "user_id": d["user_id"],
            "full_name": users.get(d["user_id"], {}).get("full_name", "Unknown"),
            "email": users.get(d["user_id"], {}).get("email", ""),
            "requested_gender": d.get("requested_gender"),
            "document_type": d.get("document_type"),
            "document_data": d.get("document_data"),
            "submitted_at": d.get("submitted_at"),
        }
        for d in docs
    ]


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
        {}, {"password_hash": 0, "phone_encrypted": 0}
    ).sort("created_at", DESCENDING).limit(200).to_list(200)
    _, kycs = await _users_map([r["_id"] for r in rows])
    return [
        {
            "id": r["_id"],
            "email": r["email"],
            "full_name": r["full_name"],
            "role": r.get("role", "USER"),
            "role_mode": r.get("role_mode", "PASSENGER"),
            "google_linked": bool(r.get("google_sub")),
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
    if body.blocked:
        await db.database["user_sessions"].update_many(
            {"user_id": target, "revoked": False}, {"$set": {"revoked": True}}
        )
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
    await _expire_stale_pools()
    query: dict = {"status": {"$in": OPEN_STATUSES}, **(await visible_policy_filter(user["id"]))}
    if pool_type is not None:
        query["pool_type"] = pool_type
    docs = await db.database["ride_pools"].find(query).sort("window_start", ASCENDING).limit(limit).to_list(limit)
    return await _pools_public_list(docs)


@app.post("/pools/search")
async def search_pools(body: SearchIn, user: dict = Depends(current_user)):
    await _expire_stale_pools()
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
    now = _utcnow()
    ws = _as_utc(body.window_start)
    we = _as_utc(body.window_end)
    if ws < now - timedelta(minutes=2):
        raise HTTPException(422, "Departure time cannot be in the past")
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
    if await _has_overlapping_ride(user["id"], ws, we):
        raise HTTPException(409, "You already have another active ride overlapping this time window")

    res = settings.h3_resolution
    pcell = h3.latlng_to_cell(body.pickup.lat, body.pickup.lng, res)
    dcell = h3.latlng_to_cell(body.drop.lat, body.drop.lng, res)
    is_driver = body.ride_mode == "DRIVER_RIDE"
    per_seat = (body.base_cab_fare_paise // 100) * 100
    occupied = 0 if is_driver else 1
    pid = str(uuid.uuid4())

    doc = {
        "_id": pid,
        "creator_id": user["id"],
        "ride_mode": body.ride_mode,
        "pool_type": body.pool_type,
        "gender_policy": body.gender_policy,
        "status": "OPEN",
        "fare_locked": False,
        "pickup_neighborhood": body.pickup_neighborhood,
        "drop_neighborhood": body.drop_neighborhood,
        "pickup_h3_cell": pcell,
        "drop_h3_cell": dcell,
        "pickup_geom": _geojson_point(body.pickup.lat, body.pickup.lng),
        "drop_geom": _geojson_point(body.drop.lat, body.drop.lng),
        "window_start": ws,
        "window_end": we,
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
        "no_show": False,
        "joined_at": now,
    })
    users, kycs = await _users_map([user["id"]])
    return pool_public(doc, users.get(user["id"]), kycs.get(user["id"]))


@app.get("/pools/{pool_id}/passengers")
async def pool_passengers(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    await get_visible_pool(pool_id, user["id"])
    pid = str(pool_id)
    viewer_is_member = bool(
        await db.database["pool_members"].find_one({"pool_id": pid, "user_id": user["id"]}, {"_id": 1})
    )
    members = await db.database["pool_members"].find({"pool_id": pid}).sort("joined_at", ASCENDING).to_list(20)
    users, kycs = await _users_map([m["user_id"] for m in members])
    out = []
    for m in members:
        u = users.get(m["user_id"])
        if not u:
            continue
        out.append({
            **_profile_public(u, kycs.get(m["user_id"]), reveal_phone=viewer_is_member),
            "is_creator": bool(m.get("is_creator")),
            "no_show": bool(m.get("no_show", False)),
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
        members = await db.database["pool_members"].find({"pool_id": pid}).to_list(20)
        pickups = []
        for m in members:
            lat, lng = _point_latlng(m["exact_pickup_geom"])
            pickups.append({"user_id": m["user_id"], "lat": lat, "lng": lng})
        d["member_pickups"] = pickups
        if doc.get("status") == "IN_PROGRESS" and doc.get("driver_location"):
            dlat, dlng = _point_latlng(doc["driver_location"])
            d["driver_location"] = {"lat": dlat, "lng": dlng}
    req = await db.database["pool_requests"].find_one(
        {"pool_id": pid, "requester_id": user["id"]}, {"_id": 1, "status": 1}
    )
    d["my_request"] = {"id": req["_id"], "status": req["status"]} if req else None
    return d


# --------------------------------------------------------------------------- join requests & membership


@app.post("/pools/{pool_id}/requests", status_code=201, dependencies=[Depends(rate_limit("pool_request", 20, 60))])
async def create_request(pool_id: uuid.UUID, body: JoinRequestIn, user: dict = Depends(current_user)):
    # Block users with unmarked dues older than 24h
    cutoff = _utcnow() - timedelta(hours=24)
    overdue = await db.database["payment_dues"].find_one({
        "payer_id": user["id"],
        "status": "DUE",
        "created_at": {"$lt": cutoff},
    })
    if overdue:
        raise HTTPException(
            402,
            "You have an unmarked payment due older than 24 hours. Mark it paid in Payments before booking a new ride.",
        )

    p = await get_visible_pool(pool_id, user["id"])
    pid = str(pool_id)
    if p["status"] not in OPEN_STATUSES:
        raise HTTPException(409, "Pool is not accepting requests")
    if _as_utc(p["window_end"]) < _utcnow():
        raise HTTPException(409, "This ride window has already expired")
    if p["occupied_seats"] >= p["max_seats"]:
        raise HTTPException(409, "Pool is full")
    if await db.database["pool_members"].find_one({"pool_id": pid, "user_id": user["id"]}, {"_id": 1}):
        raise HTTPException(409, "You are already in this pool")
    if await _has_overlapping_ride(user["id"], _as_utc(p["window_start"]), _as_utc(p["window_end"]), exclude_pool_id=pid):
        raise HTTPException(409, "You already have another active ride overlapping this time window")

    plat, plng = _point_latlng(p["pickup_geom"])
    dlat, dlng = _point_latlng(p["drop_geom"])
    drop = body.drop or LatLng(lat=dlat, lng=dlng)
    detour = Routing.detour_minutes(
        (plat, plng), (dlat, dlng),
        (body.pickup.lat, body.pickup.lng), (drop.lat, drop.lng),
    )
    if not Routing.within_cap(detour):
        raise HTTPException(422, f"Detour of {detour} min exceeds the {int(MAX_DETOUR_MINS)}-minute cap")

    is_driver_ride = p.get("ride_mode") == "DRIVER_RIDE"
    needed = 1 if is_driver_ride else max(1, await db.database["pool_members"].count_documents({"pool_id": pid}))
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
            "pickup_h3_cell": h3.latlng_to_cell(lat, lng, settings.h3_resolution),
        })
    return out


async def _recalc_pending_approvals(pool_id: str, member_count: int) -> None:
    pending = await db.database["pool_requests"].find({"pool_id": pool_id, "status": "PENDING"}).to_list(100)
    for pr in pending:
        await db.database["pool_requests"].update_one(
            {"_id": pr["_id"]},
            {"$set": {"approvals_needed": max(1, member_count), "updated_at": _utcnow()}},
        )


@app.post("/pools/{pool_id}/requests/{request_id}/approve")
async def approve_request(pool_id: uuid.UUID, request_id: uuid.UUID, user: dict = Depends(current_user)):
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
        if await _has_overlapping_ride(
            req["requester_id"], _as_utc(p["window_start"]), _as_utc(p["window_end"]), exclude_pool_id=pid
        ):
            raise HTTPException(409, "Rider already joined another overlapping ride")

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

        is_driver_ride = p.get("ride_mode") == "DRIVER_RIDE"
        occupied = p["occupied_seats"] + 1
        new_per = p["per_seat_fare_paise"] if is_driver_ride else ((p["base_cab_fare_paise"] // occupied) // 100) * 100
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
                "no_show": False,
                "joined_at": now,
            })
        except DuplicateKeyError:
            pass

        if not is_driver_ride:
            member_count = await db.database["pool_members"].count_documents({"pool_id": pid})
            await _recalc_pending_approvals(pid, member_count)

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


@app.post("/pools/{pool_id}/leave")
async def leave_ride(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    pid = str(pool_id)
    p = await db.database["ride_pools"].find_one({"_id": pid})
    if not p:
        raise HTTPException(404, "Pool not found")
    if p["status"] in ("IN_PROGRESS", "COMPLETED", "CANCELLED"):
        raise HTTPException(409, f"Cannot leave a ride that is {p['status']}")
    m = await require_member(pool_id, user["id"])
    if m.get("is_creator"):
        raise HTTPException(400, "Host/driver cannot leave; cancel the ride instead")

    now = _utcnow()
    await db.database["pool_members"].delete_one({"pool_id": pid, "user_id": user["id"]})
    await db.database["pool_requests"].update_one(
        {"pool_id": pid, "requester_id": user["id"], "status": "APPROVED"},
        {"$set": {"status": "CANCELLED", "updated_at": now}},
    )
    occupied = max(0, p["occupied_seats"] - 1)
    is_driver_ride = p.get("ride_mode") == "DRIVER_RIDE"
    if is_driver_ride:
        new_per = p["per_seat_fare_paise"]
    else:
        divisor = max(1, occupied)
        new_per = ((p["base_cab_fare_paise"] // divisor) // 100) * 100
    new_status = "OPEN" if p["status"] == "LOCKED" and occupied < p["max_seats"] else p["status"]

    await db.database["ride_pools"].update_one(
        {"_id": pid},
        {
            "$set": {
                "occupied_seats": occupied,
                "per_seat_fare_paise": new_per,
                "status": new_status,
                "updated_at": now,
            },
            "$inc": {"version": 1},
        },
    )
    if not is_driver_ride:
        member_count = await db.database["pool_members"].count_documents({"pool_id": pid})
        await _recalc_pending_approvals(pid, member_count)

    await announce(pid, f"{user['full_name']} left the ride. Seats filled: {occupied}/{p['max_seats']}.", "member")
    await notify_pool(pid, "member.left", {"occupied_seats": occupied, "per_seat_fare_paise": new_per})
    return {"status": "LEFT", "occupied_seats": occupied, "per_seat_fare_paise": new_per}


@app.post("/pools/{pool_id}/cancel")
async def cancel_ride(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    pid = str(pool_id)
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the host/driver can cancel the ride")
    now = _utcnow()
    row = await db.database["ride_pools"].find_one_and_update(
        {"_id": pid, "status": {"$in": ["OPEN", "PENDING_APPROVAL", "LOCKED", "IN_PROGRESS"]}},
        {"$set": {"status": "CANCELLED", "updated_at": now}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(409, "Ride cannot be cancelled")
    await db.database["pool_requests"].update_many(
        {"pool_id": pid, "status": "PENDING"},
        {"$set": {"status": "EXPIRED", "updated_at": now}},
    )
    await announce(pid, f"Ride was cancelled by {user['full_name']}.", "info")
    await notify_pool(pid, "pool.cancelled")
    return {"status": "CANCELLED"}


@app.post("/pools/{pool_id}/no-show/{target_user_id}")
async def mark_no_show(pool_id: uuid.UUID, target_user_id: uuid.UUID, user: dict = Depends(current_user)):
    pid = str(pool_id)
    tid = str(target_user_id)
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the host/driver can mark a no-show")
    if tid == user["id"]:
        raise HTTPException(400, "Cannot mark yourself as no-show")
    p = await db.database["ride_pools"].find_one({"_id": pid})
    if not p or p["status"] != "IN_PROGRESS":
        raise HTTPException(409, "No-show can only be marked while the ride is in progress")
    res = await db.database["pool_members"].update_one(
        {"pool_id": pid, "user_id": tid},
        {"$set": {"no_show": True}},
    )
    if res.matched_count == 0:
        raise HTTPException(404, "Rider is not in this pool")
    await announce(pid, "A passenger was marked as no-show.", "info")
    await notify_pool(pid, "member.no_show", {"user_id": tid})
    return {"ok": True}


# --------------------------------------------------------------------------- lifecycle, live location, ratings


@app.post("/pools/{pool_id}/start")
async def start_pool(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    pid = str(pool_id)
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the pool creator can start the ride")
    existing = await db.database["ride_pools"].find_one({"_id": pid})
    if not existing:
        raise HTTPException(404, "Pool not found")
    min_seats = 1 if existing.get("ride_mode") == "DRIVER_RIDE" else 2
    row = await db.database["ride_pools"].find_one_and_update(
        {
            "_id": pid,
            "status": {"$in": ["OPEN", "PENDING_APPROVAL", "LOCKED"]},
            "occupied_seats": {"$gte": min_seats},
        },
        {"$set": {"status": "IN_PROGRESS", "fare_locked": True, "updated_at": _utcnow()}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(409, f"Ride cannot be started (needs {min_seats}+ booked rider(s) and open/locked status)")
    await announce(pid, "Ride started! Fare is locked.", "info")
    await notify_pool(pid, "pool.started")
    return {"status": row["status"], "fare_locked": True}


@app.post("/pools/{pool_id}/location")
async def update_driver_location(pool_id: uuid.UUID, body: LatLng, user: dict = Depends(current_user)):
    """Live driver/host GPS updates allowed ONLY during IN_PROGRESS rides."""
    pid = str(pool_id)
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the driver/host can broadcast ride location")
    p = await db.database["ride_pools"].find_one({"_id": pid}, {"status": 1})
    if not p or p["status"] != "IN_PROGRESS":
        raise HTTPException(409, "Live location is only active while the ride is in progress")
    now = _utcnow()
    await db.database["ride_pools"].update_one(
        {"_id": pid},
        {"$set": {"driver_location": _geojson_point(body.lat, body.lng), "driver_location_at": now}},
    )
    await notify_pool(pid, "location.updated", {"lat": body.lat, "lng": body.lng})
    return {"ok": True}


@app.post("/pools/{pool_id}/complete")
async def complete_pool(pool_id: uuid.UUID, user: dict = Depends(current_user)):
    m = await require_member(pool_id, user["id"])
    if not m.get("is_creator"):
        raise HTTPException(403, "Only the pool creator can complete the ride")
    pid = str(pool_id)
    now = _utcnow()
    p = await db.database["ride_pools"].find_one_and_update(
        {"_id": pid, "status": "IN_PROGRESS"},
        {"$set": {"status": "COMPLETED", "fare_locked": True, "updated_at": now}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not p:
        raise HTTPException(409, "Pool is not in progress")

    host = await db.database["users"].find_one({"_id": p["creator_id"]}, {"upi_id": 1})
    payee_upi = host.get("upi_id") if host else None
    members = await db.database["pool_members"].find({"pool_id": pid}).to_list(20)
    fare_paise = Dues.whole_rupees_paise(p["per_seat_fare_paise"])

    dues_created = 0
    for mem in members:
        uid = mem["user_id"]
        if uid != p["creator_id"] and mem.get("seat_count", 1) > 0:
            created = await Dues.create_due(
                db.database, pid, uid, p["creator_id"], fare_paise, payee_upi_id=payee_upi
            )
            if created:
                dues_created += 1
        await db.database["users"].update_one(
            {"_id": uid},
            {"$inc": {"completed_trips": 1}, "$set": {"updated_at": now}},
        )

    await announce(pid, f"Ride completed! Direct dues of ₹{fare_paise // 100} created for riders.", "info")
    await notify_pool(pid, "pool.completed")
    return {"status": "COMPLETED", "per_seat_rupees": fare_paise // 100, "dues_created": dues_created}


@app.post("/pools/{pool_id}/ratings", status_code=201)
async def rate_rider(pool_id: uuid.UUID, body: RatingIn, user: dict = Depends(current_user)):
    pid = str(pool_id)
    ratee_id = str(body.ratee_id)
    if ratee_id == user["id"]:
        raise HTTPException(400, "Cannot rate yourself")
    p = await db.database["ride_pools"].find_one({"_id": pid})
    if not p or p["status"] != "COMPLETED":
        raise HTTPException(409, "Ratings are only allowed after a completed ride")
    await require_member(pool_id, user["id"])
    if not await db.database["pool_members"].find_one({"pool_id": pid, "user_id": ratee_id}, {"_id": 1}):
        raise HTTPException(404, "Rated user was not part of this ride")

    now = _utcnow()
    try:
        await db.database["ride_ratings"].insert_one({
            "_id": str(uuid.uuid4()),
            "pool_id": pid,
            "rater_id": user["id"],
            "ratee_id": ratee_id,
            "score": body.score,
            "comment": body.comment.strip() if body.comment else None,
            "created_at": now,
        })
    except DuplicateKeyError:
        raise HTTPException(409, "You have already rated this user for this ride")

    ratings = await db.database["ride_ratings"].find({"ratee_id": ratee_id}, {"score": 1}).to_list(1000)
    avg = round(sum(r["score"] for r in ratings) / max(1, len(ratings)), 2)
    await db.database["users"].update_one(
        {"_id": ratee_id},
        {"$set": {"avg_rating": avg, "rating_count": len(ratings), "updated_at": now}},
    )
    return {"ok": True, "new_avg_rating": avg}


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


# --------------------------------------------------------------------------- direct payments (Cash / UPI)


@app.get("/me/payments")
async def my_payments(user: dict = Depends(current_user)):
    uid = user["id"]
    owed_by_me = await db.database["payment_dues"].find({"payer_id": uid}).sort("created_at", DESCENDING).to_list(200)
    owed_to_me = await db.database["payment_dues"].find({"payee_id": uid}).sort("created_at", DESCENDING).to_list(200)

    all_docs = owed_by_me + owed_to_me
    pool_ids = list({d["pool_id"] for d in all_docs})
    user_ids = list({d["payer_id"] for d in all_docs} | {d["payee_id"] for d in all_docs})

    pools = {
        p["_id"]: p
        async for p in db.database["ride_pools"].find(
            {"_id": {"$in": pool_ids}},
            {"pickup_neighborhood": 1, "drop_neighborhood": 1, "ride_mode": 1},
        )
    }
    users, _ = await _users_map(user_ids)

    def fmt(d: dict) -> dict:
        p = pools.get(d["pool_id"], {})
        payer = users.get(d["payer_id"], {})
        payee = users.get(d["payee_id"], {})
        return {
            "id": d["_id"],
            "pool_id": d["pool_id"],
            "route": f"{p.get('pickup_neighborhood', '?')} → {p.get('drop_neighborhood', '?')}",
            "ride_mode": p.get("ride_mode", "CAB_POOL"),
            "payer_id": d["payer_id"],
            "payer_name": payer.get("full_name", "Rider"),
            "payee_id": d["payee_id"],
            "payee_name": payee.get("full_name", "Host"),
            "payee_upi_id": d.get("payee_upi_id") or payee.get("upi_id"),
            "amount_paise": d["amount_paise"],
            "amount_rupees": d["amount_rupees"],
            "status": d["status"],
            "method": d.get("method"),
            "reference": d.get("reference"),
            "created_at": d["created_at"],
            "marked_paid_at": d.get("marked_paid_at"),
            "confirmed_at": d.get("confirmed_at"),
        }

    return {
        "owed_by_me": [fmt(d) for d in owed_by_me],
        "owed_to_me": [fmt(d) for d in owed_to_me],
    }


@app.post("/payments/{due_id}/mark-paid")
async def mark_payment_paid(due_id: uuid.UUID, body: MarkPaidIn, user: dict = Depends(current_user)):
    now = _utcnow()
    row = await db.database["payment_dues"].find_one_and_update(
        {"_id": str(due_id), "payer_id": user["id"], "status": {"$in": ["DUE", "DISPUTED"]}},
        {
            "$set": {
                "status": "MARKED_PAID",
                "method": body.method,
                "reference": body.reference.strip() if body.reference else None,
                "marked_paid_at": now,
                "updated_at": now,
            }
        },
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(409, "Payment due not found or already settled")
    return {"status": row["status"], "method": row["method"]}


@app.post("/payments/{due_id}/confirm")
async def confirm_payment(
    due_id: uuid.UUID,
    body: ConfirmPaymentIn = ConfirmPaymentIn(),
    user: dict = Depends(current_user),
):
    now = _utcnow()
    existing = await db.database["payment_dues"].find_one({"_id": str(due_id), "payee_id": user["id"]})
    if not existing:
        raise HTTPException(404, "Payment due not found")
    # Payee can confirm MARKED_PAID (any method) or confirm CASH directly from DUE
    if existing["status"] == "DUE":
        if body.method and body.method != "CASH":
            raise HTTPException(409, "Only CASH payments can be confirmed directly before the rider marks paid")
        method = "CASH"
    elif existing["status"] in ("MARKED_PAID", "DISPUTED"):
        method = existing.get("method") or body.method or "UPI"
    else:
        raise HTTPException(409, f"Cannot confirm payment in {existing['status']} state")

    row = await db.database["payment_dues"].find_one_and_update(
        {"_id": str(due_id), "payee_id": user["id"]},
        {"$set": {"status": "CONFIRMED", "method": method, "confirmed_at": now, "updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    return {"status": row["status"], "method": row["method"]}


@app.post("/payments/{due_id}/dispute")
async def dispute_payment(due_id: uuid.UUID, user: dict = Depends(current_user)):
    row = await db.database["payment_dues"].find_one_and_update(
        {"_id": str(due_id), "payee_id": user["id"], "status": "MARKED_PAID"},
        {"$set": {"status": "DISPUTED", "updated_at": _utcnow()}},
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(409, "Only MARKED_PAID dues can be disputed")
    return {"status": row["status"]}


@app.post("/payments/{due_id}/waive")
async def waive_payment(due_id: uuid.UUID, user: dict = Depends(current_user)):
    row = await db.database["payment_dues"].find_one_and_update(
        {"_id": str(due_id), "payee_id": user["id"], "status": {"$in": ["DUE", "MARKED_PAID", "DISPUTED"]}},
        {"$set": {"status": "WAIVED", "updated_at": _utcnow()}},
        return_document=ReturnDocument.AFTER,
    )
    if not row:
        raise HTTPException(409, "Payment due cannot be waived")
    return {"status": row["status"]}


# --------------------------------------------------------------------------- safety


@app.post("/pools/{pool_id}/sos", status_code=201, dependencies=[Depends(rate_limit("sos", 5, 60))])
async def sos(pool_id: uuid.UUID, body: SosIn = SosIn(), user: dict = Depends(current_user)):
    await require_member(pool_id, user["id"])
    pid = str(pool_id)
    token = secrets.token_urlsafe(18)
    now = _utcnow()
    expires_at = now + timedelta(hours=24)
    if body.location is None:
        p = await db.database["ride_pools"].find_one({"_id": pid}, {"pickup_geom": 1, "driver_location": 1})
        loc_src = p.get("driver_location") or p["pickup_geom"]
        lat, lng = _point_latlng(loc_src)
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
        "expires_at": expires_at,
        "resolved": False,
        "created_at": now,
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
    return {
        "event_id": eid,
        "share_token": token,
        "track_url": f"/track/{token}",
        "expires_at": expires_at,
        "emergency_number": "112",
        "emergency_contact": user.get("emergency_contact"),
    }


@app.get("/track/{share_token}")
async def track(share_token: str):
    ev = await db.database["safety_events"].find_one({"share_token": share_token})
    if not ev:
        raise HTTPException(404, "Unknown share token")
    if ev.get("expires_at") and _as_utc(ev["expires_at"]) < _utcnow():
        raise HTTPException(410, "This live trip share link has expired")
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
        "updated_at": _as_utc(p.get("driver_location_at") or ev["created_at"]),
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
    return [
        {
            "request_id": r["_id"],
            "pool_id": r["pool_id"],
            "status": r["status"],
            "approvals_count": r["approvals_count"],
            "approvals_needed": r["approvals_needed"],
            "detour_eta_mins": float(r["detour_eta_mins"]),
            "pickup_neighborhood": pools.get(r["pool_id"], {}).get("pickup_neighborhood"),
            "drop_neighborhood": pools.get(r["pool_id"], {}).get("drop_neighborhood"),
            "window_start": pools.get(r["pool_id"], {}).get("window_start"),
        }
        for r in reqs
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
async def chat_ws(ws: WebSocket, pool_id: uuid.UUID, ticket: str = Query(...)):
    uid = await db.redis.get(f"ws_ticket:{ticket}")
    if not uid:
        await ws.close(code=4401, reason="Invalid or expired socket ticket")
        return
    await db.redis.delete(f"ws_ticket:{ticket}")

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
                    await hub.publish(pid, {
                        "type": "typing",
                        "user_id": uid,
                        "user_name": user["full_name"],
                        "is_typing": bool(payload.get("is_typing")),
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
