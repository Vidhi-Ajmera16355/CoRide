"""Integration tests against the running API (docker compose up --build, then:
    docker compose exec api pytest -q
"""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.providers import MockRoutingProvider as Routing

API = os.getenv("API_URL", "http://localhost:8000")
KORAMANGALA = {"lat": 12.9352, "lng": 77.6245}
KIA_T1 = {"lat": 13.1989, "lng": 77.7068}


def client() -> httpx.Client:
    return httpx.Client(base_url=API, timeout=15)


def login(email: str) -> dict:
    with client() as c:
        r = c.post("/auth/login", json={"email": email, "password": "password123"})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ---------------------------------------------------------------- unit-level

def test_routing_detour_and_cap():
    assert Routing.haversine_km(12.9352, 77.6245, 12.9352, 77.6245) == 0
    d = Routing.detour_minutes((12.9116, 77.6474), (13.1969, 77.7130), (12.9352, 77.6245))
    assert 0 <= d < 15 and Routing.within_cap(d)
    far = Routing.detour_minutes((12.9116, 77.6474), (13.1969, 77.7130), (12.4244, 75.7382))
    assert not Routing.within_cap(far)


# ---------------------------------------------------------------- integration

def test_health():
    with client() as c:
        r = c.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["mongodb"] is True
    assert body["redis"] is True


def test_male_never_sees_women_only_pools():
    for email in ("rohan@example.com", "kabir@example.com"):
        h = login(email)
        with client() as c:
            pools = c.get("/pools", headers=h).json()
            assert pools, "male user should still see OPEN pools"
            assert all(p["gender_policy"] != "WOMEN_ONLY" for p in pools)
            found = c.post(
                "/pools/search",
                headers=h,
                json={"pickup": {"lat": 12.9116, "lng": 77.6474},
                      "drop": {"lat": 13.1969, "lng": 77.7130}},
            ).json()
            assert all(p["gender_policy"] != "WOMEN_ONLY" for p in found)


def test_women_never_see_men_only_pools_and_women_see_women_only():
    h = login("priya@example.com")
    with client() as c:
        pools = c.get("/pools", headers=h).json()
    policies = {p["gender_policy"] for p in pools}
    assert "MEN_ONLY" not in policies
    assert "WOMEN_ONLY" in policies


def test_direct_access_to_restricted_pool_is_forbidden():
    ana = login("ananya@example.com")
    with client() as c:
        women_pool = next(p for p in c.get("/pools", headers=ana).json() if p["gender_policy"] == "WOMEN_ONLY")
        rohan = login("rohan@example.com")
        assert c.get(f"/pools/{women_pool['id']}", headers=rohan).status_code == 403
        r = c.post(f"/pools/{women_pool['id']}/requests", headers=rohan, json={"pickup": KORAMANGALA})
        assert r.status_code == 403


def test_restricted_pool_creation_blocked_for_wrong_gender():
    h = login("rohan@example.com")
    now = datetime.now(timezone.utc)
    body = {
        "pool_type": "AIRPORT_DROP", "gender_policy": "WOMEN_ONLY",
        "pickup_neighborhood": "X", "drop_neighborhood": "Y", "pickup": KORAMANGALA, "drop": KIA_T1,
        "window_start": (now + timedelta(hours=2)).isoformat(),
        "window_end": (now + timedelta(hours=3)).isoformat(),
        "max_seats": 3, "base_cab_fare_paise": 100000,
    }
    with client() as c:
        assert c.post("/pools", headers=h, json=body).status_code == 403


def test_no_exact_coordinates_leak():
    h = login("priya@example.com")
    with client() as c:
        raw = c.get("/pools", headers=h).text + c.post(
            "/pools/search", headers=h,
            json={"pickup": KORAMANGALA, "drop": KIA_T1}).text
    for forbidden in ("pickup_geom", "drop_geom", "exact_pickup", "_plat", "_plng"):
        assert forbidden not in raw


def test_last_seat_race_exactly_one_winner():
    """Two riders are pending for the single remaining seat; two simultaneous approvals -> one 200, one 409."""
    rohan = login("rohan@example.com")
    now = datetime.now(timezone.utc)
    with client() as c:
        pool = c.post("/pools", headers=rohan, json={
            "pool_type": "AIRPORT_DROP", "gender_policy": "OPEN",
            "pickup_neighborhood": "Koramangala Test", "drop_neighborhood": "KIA T1",
            "pickup": KORAMANGALA, "drop": KIA_T1,
            "window_start": (now + timedelta(hours=5)).isoformat(),
            "window_end": (now + timedelta(hours=6)).isoformat(),
            "max_seats": 2, "base_cab_fare_paise": 100001,
        })
        assert pool.status_code == 201, pool.text
        pid = pool.json()["id"]
        req_ids = []
        for email in ("priya@example.com", "ananya@example.com"):
            h = login(email)
            r = c.post(f"/pools/{pid}/requests", headers=h, json={"pickup": KORAMANGALA})
            assert r.status_code == 201, r.text
            req_ids.append(r.json()["id"])

    def approve(rid):
        with client() as c2:
            return c2.post(f"/pools/{pid}/requests/{rid}/approve", headers=rohan).status_code

    with ThreadPoolExecutor(2) as ex:
        codes = sorted(ex.map(approve, req_ids))
    assert codes == [200, 409], codes

    with client() as c:
        detail = c.get(f"/pools/{pid}", headers=rohan).json()
    assert detail["occupied_seats"] == 2 and detail["status"] == "LOCKED"
    assert detail["per_seat_fare_paise"] == 100001 // 2  # integer paise, floor division
    assert isinstance(detail["per_seat_fare_paise"], int)
