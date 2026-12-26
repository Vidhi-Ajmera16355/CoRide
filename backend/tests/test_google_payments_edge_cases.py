"""Tests for Google Sign-In, cookies/CSRF, WS tickets, direct Cash/UPI dues, and edge cases."""
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from starlette.testclient import TestClient

from app import db, main
from app.config import settings
from app.security import create_token, hash_password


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
                if "$lt" in v and (d.get(k) is None or d.get(k) >= v["$lt"]):
                    return False
                if "$gt" in v and (d.get(k) is None or d.get(k) <= v["$gt"]):
                    return False
                if "$gte" in v and (d.get(k) is None or d.get(k) < v["$gte"]):
                    return False
            elif d.get(k) != v:
                return False
        return True

    async def count_documents(self, q):
        return sum(1 for d in self.docs if self._match(d, q))

    async def find_one(self, q, proj=None):
        for d in self.docs:
            if self._match(d, q):
                return dict(d)
        return None

    def find(self, q=None, proj=None):
        q = q or {}
        return _FakeCursor([dict(d) for d in self.docs if self._match(d, q)])

    async def insert_one(self, doc):
        if "rater_id" in doc and any(
            x.get("pool_id") == doc["pool_id"]
            and x.get("rater_id") == doc["rater_id"]
            and x.get("ratee_id") == doc["ratee_id"]
            for x in self.docs
        ):
            from pymongo.errors import DuplicateKeyError
            raise DuplicateKeyError("dup rating")
        self.docs.append(dict(doc))

    async def delete_one(self, q):
        for i, d in enumerate(self.docs):
            if self._match(d, q):
                self.docs.pop(i)
                return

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
            self.docs.append(target)
        if "$set" in upd:
            target.update(upd["$set"])
        if "$inc" in upd:
            for k, v in upd["$inc"].items():
                target[k] = (target.get(k) or 0) + v
        if "$addToSet" in upd:
            for k, v in upd["$addToSet"].items():
                arr = list(target.get(k) or [])
                if v not in arr:
                    arr.append(v)
                target[k] = arr
        return dict(target)

    async def update_one(self, q, upd, upsert=False):
        await self.find_one_and_update(q, upd, upsert=upsert)

    async def update_many(self, q, upd):
        for d in self.docs:
            if self._match(d, q) and "$set" in upd:
                d.update(upd["$set"])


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
def client():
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


def test_google_signin_safe_linking_and_admin_guard(client):
    c, fake_db = client
    settings.google_client_id = "test-google-client-id"
    settings.admin_emails.add("boss@gmail.com")

    # 1. Non-Gmail custom domain with existing password requires link_password
    uid_corp = str(uuid.uuid4())
    fake_db["users"].docs.append({
        "_id": uid_corp,
        "email": "alice@company.com",
        "password_hash": hash_password("Secret1234!"),
        "password_disabled": False,
        "google_sub": None,
        "full_name": "Alice Corp",
        "role": "USER",
        "is_blocked": False,
    })

    with patch("app.main.google_id_token.verify_oauth2_token") as mock_verify:
        mock_verify.return_value = {
            "sub": "sub-alice",
            "email": "alice@company.com",
            "email_verified": True,
            "name": "Alice Corp",
        }
        r1 = c.post("/auth/google", json={"credential": "x" * 30})
        assert r1.status_code == 409
        assert r1.json()["detail"]["code"] == "LINK_PASSWORD_REQUIRED"

        # With correct password -> links, disables old password, sets cookies
        r2 = c.post("/auth/google", json={"credential": "x" * 30, "link_password": "Secret1234!"})
        assert r2.status_code == 200
        assert fake_db["users"].docs[0]["google_sub"] == "sub-alice"
        assert fake_db["users"].docs[0]["password_disabled"] is True
        assert fake_db["users"].docs[0]["password_hash"] is None
        assert "coride_access" in r2.cookies and "coride_refresh" in r2.cookies and "coride_csrf" in r2.cookies

        # Old password login is now blocked
        assert c.post("/auth/login", json={"email": "alice@company.com", "password": "Secret1234!"}).status_code == 403

    # 2. Gmail auto-links & grants ADMIN only via verified Google Sign-In
    with patch("app.main.google_id_token.verify_oauth2_token") as mock_verify:
        mock_verify.return_value = {
            "sub": "sub-boss",
            "email": "boss@gmail.com",
            "email_verified": True,
            "name": "Boss Admin",
        }
        rb = c.post("/auth/google", json={"credential": "y" * 30})
        assert rb.status_code == 200
        assert rb.json()["needs_phone"] is True
        boss_doc = next(u for u in fake_db["users"].docs if u["email"] == "boss@gmail.com")
        assert boss_doc["role"] == "ADMIN"

    # 3. Password registration with an ADMIN_EMAILS address NEVER grants admin
    reg = c.post("/auth/register", json={
        "email": "boss2@gmail.com", "password": "Password123!", "full_name": "Fake Boss"
    })
    settings.admin_emails.add("boss2@gmail.com")
    assert reg.status_code == 201
    fake_boss = next(u for u in fake_db["users"].docs if u["email"] == "boss2@gmail.com")
    assert fake_boss["role"] == "USER"


def test_rate_limit_cannot_be_bypassed_with_fake_bearer(client):
    c, _ = client
    codes = []
    for i in range(16):
        r = c.post(
            "/auth/login",
            headers={"Authorization": f"Bearer fake-bypass-token-{i}"},
            json={"email": "x@x.com", "password": "wrongpassword"},
        )
        codes.append(r.status_code)
    assert codes[-1] == 429


def test_encrypted_phone_revealed_only_to_confirmed_members(client):
    c, fake_db = client
    now = datetime.now(timezone.utc)
    r1 = c.post("/auth/register", json={
        "email": "host@test.com", "password": "Password123!", "full_name": "Host", "phone": "9876543210"
    })
    assert r1.status_code == 201
    host_doc = fake_db["users"].docs[0]
    assert host_doc["phone_encrypted"] != "9876543210"
    assert host_doc["phone_masked"] == "+91-XXXXX-XX10"

    r2 = c.post("/auth/register", json={
        "email": "other@test.com", "password": "Password123!", "full_name": "Other", "phone": "9123456789"
    })
    hh = {"Authorization": f"Bearer {r1.json()['access_token']}"}
    oh = {"Authorization": f"Bearer {r2.json()['access_token']}"}

    pool = c.post("/pools", headers=hh, json={
        "ride_mode": "CAB_POOL", "pool_type": "CITY_CORRIDOR", "gender_policy": "OPEN",
        "pickup_neighborhood": "A", "drop_neighborhood": "B",
        "pickup": {"lat": 12.9352, "lng": 77.6245}, "drop": {"lat": 13.1989, "lng": 77.7068},
        "window_start": (now + timedelta(hours=2)).isoformat(),
        "window_end": (now + timedelta(hours=3)).isoformat(),
        "max_seats": 3, "base_cab_fare_paise": 100500,
    })
    pid = pool.json()["id"]

    # Non-member sees phone=None
    pax_non = c.get(f"/pools/{pid}/passengers", headers=oh).json()
    assert pax_non[0]["phone"] is None
    assert pax_non[0]["phone_masked"] == "+91-XXXXX-XX10"

    # Confirmed member (host) sees decrypted phone
    pax_mem = c.get(f"/pools/{pid}/passengers", headers=hh).json()
    assert pax_mem[0]["phone"] == "9876543210"


def test_ws_ticket_auth_and_direct_payments_and_edge_cases(client):
    c, fake_db = client
    now = datetime.now(timezone.utc)
    host_id, rider_id = str(uuid.uuid4()), str(uuid.uuid4())
    fake_db["users"].docs.extend([
        {"_id": host_id, "email": "h@t.com", "full_name": "Host", "upi_id": "host@okaxis", "role": "USER", "is_blocked": False},
        {"_id": rider_id, "email": "r@t.com", "full_name": "Rider", "role": "USER", "is_blocked": False},
    ])
    hh = {"Authorization": f"Bearer {create_token(host_id)}"}
    rh = {"Authorization": f"Bearer {create_token(rider_id)}"}

    # Past departure rejected
    past_res = c.post("/pools", headers=hh, json={
        "ride_mode": "CAB_POOL", "pool_type": "CITY_CORRIDOR", "gender_policy": "OPEN",
        "pickup_neighborhood": "A", "drop_neighborhood": "B",
        "pickup": {"lat": 12.9352, "lng": 77.6245}, "drop": {"lat": 13.1989, "lng": 77.7068},
        "window_start": (now - timedelta(hours=1)).isoformat(),
        "window_end": (now + timedelta(hours=1)).isoformat(),
        "max_seats": 3, "base_cab_fare_paise": 100000,
    })
    assert past_res.status_code == 422

    # Create valid cab pool (₹1005 -> split 2 ways = ₹502 whole rupees)
    pool = c.post("/pools", headers=hh, json={
        "ride_mode": "CAB_POOL", "pool_type": "CITY_CORRIDOR", "gender_policy": "OPEN",
        "pickup_neighborhood": "A", "drop_neighborhood": "B",
        "pickup": {"lat": 12.9352, "lng": 77.6245}, "drop": {"lat": 13.1989, "lng": 77.7068},
        "window_start": (now + timedelta(hours=2)).isoformat(),
        "window_end": (now + timedelta(hours=3)).isoformat(),
        "max_seats": 3, "base_cab_fare_paise": 100500,
    })
    assert pool.status_code == 201
    pid = pool.json()["id"]

    # Join & approve
    req = c.post(f"/pools/{pid}/requests", headers=rh, json={"pickup": {"lat": 12.9352, "lng": 77.6245}})
    rid = req.json()["id"]
    assert c.post(f"/pools/{pid}/requests/{rid}/approve", headers=hh).status_code == 200

    # WS ticket works without JWT in URL
    tkt = c.post("/auth/ws-ticket", headers=rh).json()["ticket"]
    with c.websocket_connect(f"/ws/pools/{pid}/chat?ticket={tkt}") as ws:
        hist = ws.receive_json()
        assert hist["type"] == "history"

    # Start & Complete -> creates whole-rupee due (₹502)
    assert c.post(f"/pools/{pid}/start", headers=hh).status_code == 200
    comp = c.post(f"/pools/{pid}/complete", headers=hh)
    assert comp.status_code == 200
    assert comp.json()["per_seat_rupees"] == 502

    # Rider marks paid via UPI, host confirms
    pay = c.get("/me/payments", headers=rh).json()
    due_id = pay["owed_by_me"][0]["id"]
    assert pay["owed_by_me"][0]["payee_upi_id"] == "host@okaxis"
    assert pay["owed_by_me"][0]["amount_rupees"] == 502
    assert c.post(f"/payments/{due_id}/mark-paid", headers=rh, json={"method": "UPI"}).status_code == 200
    assert c.post(f"/payments/{due_id}/confirm", headers=hh, json={}).status_code == 200

    # Post-ride rating allowed once
    assert c.post(f"/pools/{pid}/ratings", headers=rh, json={"ratee_id": host_id, "score": 5}).status_code == 201
    assert c.post(f"/pools/{pid}/ratings", headers=rh, json={"ratee_id": host_id, "score": 4}).status_code == 409

    # Overdue (>24h) DUE blocks new ride request
    fake_db["payment_dues"].docs.append({
        "_id": str(uuid.uuid4()), "pool_id": "old", "payer_id": rider_id, "payee_id": host_id,
        "amount_paise": 10000, "amount_rupees": 100, "status": "DUE",
        "created_at": now - timedelta(hours=25),
    })
    pool2 = c.post("/pools", headers=hh, json={
        "ride_mode": "CAB_POOL", "pool_type": "CITY_CORRIDOR", "gender_policy": "OPEN",
        "pickup_neighborhood": "A", "drop_neighborhood": "B",
        "pickup": {"lat": 12.9352, "lng": 77.6245}, "drop": {"lat": 13.1989, "lng": 77.7068},
        "window_start": (now + timedelta(hours=5)).isoformat(),
        "window_end": (now + timedelta(hours=6)).isoformat(),
        "max_seats": 3, "base_cab_fare_paise": 100000,
    })
    assert c.post(
        f"/pools/{pool2.json()['id']}/requests", headers=rh, json={"pickup": {"lat": 12.9352, "lng": 77.6245}}
    ).status_code == 402
