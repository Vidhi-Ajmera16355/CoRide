"""Phase 1 security & dummy-data removal tests (no external DB required)."""
import os
import subprocess
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import db, main
from app.providers import RoutingMath
from app.security import create_token


# --------------------------------------------------------------------------- startup validation

def test_missing_or_weak_jwt_secret_fails_startup():
    env = {**os.environ, "MONGODB_URL": "mongodb://localhost:27017/coride", "JWT_SECRET": "too-short"}
    proc = subprocess.run(
        [sys.executable, "-c", "import app.config"],
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "JWT_SECRET" in proc.stderr


def test_missing_mongodb_url_fails_startup():
    env = {k: v for k, v in os.environ.items() if k not in ("MONGODB_URL", "DATABASE_URL")}
    env["JWT_SECRET"] = "x" * 40
    # Prevent load_dotenv from reading backend/.env by passing empty MONGODB_URL
    env["MONGODB_URL"] = ""
    proc = subprocess.run(
        [sys.executable, "-c", "import app.config"],
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "MONGODB_URL" in proc.stderr


def test_no_seed_module_or_mock_flights():
    with pytest.raises(ImportError):
        import app.seed  # noqa: F401
    from app import providers
    assert not hasattr(providers, "MockFlightProvider")
    assert not hasattr(providers, "MockKycProvider")


def test_routing_math_pure():
    assert RoutingMath.haversine_km(12.9352, 77.6245, 12.9352, 77.6245) == 0
    d = RoutingMath.detour_minutes((12.9116, 77.6474), (13.1969, 77.7130), (12.9352, 77.6245))
    assert 0 <= d < 15 and RoutingMath.within_cap(d)


# --------------------------------------------------------------------------- in-memory fake mongo for API security tests

class _FakeCursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def sort(self, key, direction):
        self.docs.sort(key=lambda d: d.get(key) or 0, reverse=(direction == -1))
        return self

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    async def to_list(self, n=None):
        return self.docs[:n] if n else self.docs

    def __aiter__(self):
        self._i = 0
        return self

    async def __anext__(self):
        if self._i >= len(self.docs):
            raise StopAsyncIteration
        d = self.docs[self._i]
        self._i += 1
        return d


class _FakeCol:
    def __init__(self):
        self.docs = []

    def _match(self, d, q):
        for k, v in q.items():
            if isinstance(v, dict):
                if "$in" in v and d.get(k) not in v["$in"]:
                    return False
                if "$ne" in v and d.get(k) == v["$ne"]:
                    return False
            elif d.get(k) != v:
                return False
        return True

    async def find_one(self, q, proj=None):
        for d in self.docs:
            if self._match(d, q):
                out = dict(d)
                if proj and proj.get("document_data") == 0:
                    out.pop("document_data", None)
                return out
        return None

    def find(self, q=None, proj=None):
        q = q or {}
        return _FakeCursor([dict(d) for d in self.docs if self._match(d, q)])

    async def insert_one(self, doc):
        if "email" in doc and any(x.get("email") == doc["email"] for x in self.docs):
            from pymongo.errors import DuplicateKeyError
            raise DuplicateKeyError("dup")
        self.docs.append(dict(doc))

    async def find_one_and_update(self, q, upd, upsert=False, return_document=None):
        target = None
        for d in self.docs:
            if self._match(d, q):
                target = d
                break
        if target is None:
            if not upsert:
                return None
            target = dict(q)
            if "$setOnInsert" in upd:
                target.update(upd["$setOnInsert"])
            self.docs.append(target)
        if "$set" in upd:
            target.update(upd["$set"])
        if "$unset" in upd:
            for k in upd["$unset"]:
                target.pop(k, None)
        return dict(target)

    async def update_one(self, q, upd, upsert=False):
        await self.find_one_and_update(q, upd, upsert=upsert)


class _FakeDB:
    def __init__(self):
        self.cols = {
            name: _FakeCol()
            for name in (
                "users", "user_sessions", "kyc_verifications", "ride_pools", "pool_members",
                "pool_requests", "payment_dues", "ride_ratings", "chat_messages", "chat_reads", "safety_events",
            )
        }

    def __getitem__(self, k):
        return self.cols[k]


@pytest.fixture()
def api_client():
    fake_db = _FakeDB()
    db.database = fake_db
    db.redis = db.InMemoryRedis()
    db.redis_mode = "memory"

    @asynccontextmanager
    async def _noop(app):
        yield

    orig = main.app.router.lifespan_context
    main.app.router.lifespan_context = _noop
    with TestClient(main.app) as c:
        yield c, fake_db
    main.app.router.lifespan_context = orig


def test_kyc_admin_review_and_document_deletion(api_client):
    c, fake_db = api_client
    uid = str(uuid.uuid4())
    admin_id = str(uuid.uuid4())
    fake_db["users"].docs.extend([
        {"_id": uid, "email": "u@test.com", "full_name": "User", "role": "USER", "is_blocked": False},
        {"_id": admin_id, "email": "admin@test.com", "full_name": "Admin", "role": "ADMIN", "is_blocked": False},
    ])
    uh = {"Authorization": f"Bearer {create_token(uid)}"}
    ah = {"Authorization": f"Bearer {create_token(admin_id, auth_method='google')}"}
    fake_db["users"].docs[1]["google_sub"] = "g-admin-sub"
    from app.config import settings
    settings.admin_emails.add("admin@test.com")

    # Old self-verify endpoint is removed
    assert c.post("/kyc/verify", headers=uh, json={"gender": "FEMALE"}).status_code == 404

    # Submit KYC -> stays PENDING, gender-restricted pool creation still blocked (403)
    r = c.post("/kyc/submit", headers=uh, json={
        "gender": "FEMALE", "document_type": "GOVT_ID", "document_data": "base64-id-doc-payload-123456"
    })
    assert r.status_code == 202
    assert r.json()["status"] == "PENDING"
    assert "document_data" in fake_db["kyc_verifications"].docs[0]

    now = datetime.now(timezone.utc)
    pool_body = {
        "pool_type": "AIRPORT_DROP", "gender_policy": "WOMEN_ONLY",
        "pickup_neighborhood": "A", "drop_neighborhood": "B",
        "pickup": {"lat": 12.91, "lng": 77.64}, "drop": {"lat": 13.19, "lng": 77.71},
        "window_start": (now + timedelta(hours=2)).isoformat(),
        "window_end": (now + timedelta(hours=3)).isoformat(),
        "max_seats": 3, "base_cab_fare_paise": 100000,
    }
    assert c.post("/pools", headers=uh, json=pool_body).status_code == 403

    # Non-admin cannot review KYC
    assert c.post(f"/admin/kyc/{uid}/review", headers=uh, json={"approve": True}).status_code == 403

    # Admin approves -> VERIFIED and ID document deleted immediately
    rev = c.post(f"/admin/kyc/{uid}/review", headers=ah, json={"approve": True})
    assert rev.status_code == 200
    assert rev.json()["status"] == "VERIFIED"
    assert rev.json()["document_deleted"] is True
    assert "document_data" not in fake_db["kyc_verifications"].docs[0]

    # Now user can create WOMEN_ONLY pool
    assert c.post("/pools", headers=uh, json=pool_body).status_code == 201


def test_rate_limit_blocks_excess_requests(api_client):
    c, _ = api_client
    codes = []
    for _ in range(16):
        r = c.post("/auth/login", json={"email": "nobody@test.com", "password": "wrongpassword"})
        codes.append(r.status_code)
    assert codes[-1] == 429


def test_blocked_user_rejected_on_api_and_socket(api_client):
    c, fake_db = api_client
    uid = str(uuid.uuid4())
    pid = str(uuid.uuid4())
    fake_db["users"].docs.append({
        "_id": uid, "email": "b@test.com", "full_name": "Blocked", "role": "USER", "is_blocked": True
    })
    fake_db["pool_members"].docs.append({"_id": "m1", "pool_id": pid, "user_id": uid})
    tok = create_token(uid)
    assert c.get("/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
    import asyncio
    asyncio.run(db.redis.set("ws_ticket:blocked-tkt", uid, ex=30))
    with pytest.raises(WebSocketDisconnect) as exc:
        with c.websocket_connect(f"/ws/pools/{pid}/chat?ticket=blocked-tkt") as ws:
            ws.receive_text()
    assert exc.value.code == 4403
