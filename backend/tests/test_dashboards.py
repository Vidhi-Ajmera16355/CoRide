"""Tests for Rider, Cab Driver, and Admin dashboards (no external DB required)."""
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from app import db, main
from app.security import create_token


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


def test_driver_onboarding_and_driver_ride_lifecycle(client):
    c, fake_db = client
    driver_id = str(uuid.uuid4())
    rider_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    fake_db["users"].docs.extend([
        {"_id": driver_id, "email": "drv@test.com", "full_name": "Driver", "role": "USER", "role_mode": "PASSENGER", "is_blocked": False, "created_at": now},
        {"_id": rider_id, "email": "rdr@test.com", "full_name": "Rider", "role": "USER", "role_mode": "PASSENGER", "is_blocked": False, "created_at": now},
    ])
    dh = {"Authorization": f"Bearer {create_token(driver_id)}"}
    rh = {"Authorization": f"Bearer {create_token(rider_id)}"}

    # Cannot switch to DRIVER without vehicle
    assert c.patch("/me", headers=dh, json={"role_mode": "DRIVER"}).status_code == 422

    # Save vehicle & switch to DRIVER
    up = c.patch("/me", headers=dh, json={
        "role_mode": "DRIVER",
        "city": "Bengaluru",
        "vehicle": {"make_model": "Maruti Dzire", "plate_number": "KA01AB1234", "color": "White", "seat_capacity": 4},
    })
    assert up.status_code == 200
    assert up.json()["role_mode"] == "DRIVER"
    assert up.json()["vehicle"]["plate_number"] == "KA01AB1234"

    # Post DRIVER_RIDE
    ride = c.post("/pools", headers=dh, json={
        "ride_mode": "DRIVER_RIDE",
        "pool_type": "CITY_CORRIDOR",
        "gender_policy": "OPEN",
        "pickup_neighborhood": "Indiranagar 100ft Road",
        "drop_neighborhood": "KIA Terminal 1",
        "pickup": {"lat": 12.9719, "lng": 77.6412},
        "drop": {"lat": 13.1989, "lng": 77.7068},
        "window_start": (now + timedelta(hours=2)).isoformat(),
        "window_end": (now + timedelta(hours=3)).isoformat(),
        "max_seats": 3,
        "base_cab_fare_paise": 25000,
    })
    assert ride.status_code == 201, ride.text
    pid = ride.json()["id"]
    assert ride.json()["occupied_seats"] == 0
    assert ride.json()["per_seat_fare_paise"] == 25000

    # Driver sees it in /driver/rides
    dr = c.get("/driver/rides", headers=dh)
    assert dr.status_code == 200 and len(dr.json()) == 1

    # Rider requests seat
    req = c.post(f"/pools/{pid}/requests", headers=rh, json={"pickup": {"lat": 12.9719, "lng": 77.6412}})
    assert req.status_code == 201
    rid = req.json()["id"]

    # Driver approves -> occupied=1, fare stays 25000 (no split)
    app_res = c.post(f"/pools/{pid}/requests/{rid}/approve", headers=dh)
    assert app_res.status_code == 200
    assert app_res.json()["occupied_seats"] == 1
    assert app_res.json()["per_seat_fare_paise"] == 25000

    # Driver starts & completes ride
    assert c.post(f"/pools/{pid}/start", headers=dh).status_code == 200
    comp = c.post(f"/pools/{pid}/complete", headers=dh)
    assert comp.status_code == 200
    # Only passenger has a direct payment due created (not driver)
    dues = fake_db["payment_dues"].docs
    assert len(dues) == 1 and dues[0]["payer_id"] == rider_id and dues[0]["amount_rupees"] == 250


def test_admin_dashboard_endpoints_and_blocking(client):
    c, fake_db = client
    uid = str(uuid.uuid4())
    aid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    fake_db["users"].docs.extend([
        {"_id": uid, "email": "u@test.com", "full_name": "User", "role": "USER", "role_mode": "PASSENGER", "is_blocked": False, "created_at": now},
        {"_id": aid, "email": "adm@test.com", "full_name": "Admin", "role": "ADMIN", "google_sub": "g-adm", "role_mode": "PASSENGER", "is_blocked": False, "created_at": now},
    ])
    from app.config import settings
    settings.admin_emails.add("adm@test.com")
    uh = {"Authorization": f"Bearer {create_token(uid)}"}
    ah = {"Authorization": f"Bearer {create_token(aid, auth_method='google')}"}

    assert c.get("/admin/stats", headers=uh).status_code == 403
    assert c.get("/admin/users", headers=uh).status_code == 403

    st = c.get("/admin/stats", headers=ah)
    assert st.status_code == 200 and st.json()["total_users"] == 2

    # Block user -> user gets 403 on /me
    blk = c.post(f"/admin/users/{uid}/block", headers=ah, json={"blocked": True})
    assert blk.status_code == 200 and blk.json()["is_blocked"] is True
    assert c.get("/me", headers=uh).status_code == 403
