# CoRide — Production Migration Progress

## Stack
- **Backend:** FastAPI, MongoDB (`pymongo` async), built-in in-memory pub/sub & locks (or Redis when `REDIS_URL` is set), WebSockets
- **Frontend:** Next.js 14 (App Router), Tailwind CSS, Framer Motion, Leaflet + MapTiler

---

## Completed

### Phase 1: Security & Dummy Data Removal (DONE)
- Removed PostgreSQL (`backend/migrations/001_init.sql`, `postgres` service in `docker-compose.yml`).
- Removed `backend/app/seed.py`, `MockFlightProvider`, fake GPS interpolation, demo login cards, and mock KYC/flight buttons.
- Enforced startup validation for `MONGODB_URL` and strong `JWT_SECRET` (>= 32 chars).
- Admin-reviewed KYC (`POST /kyc/submit`, `GET /kyc/status`, `POST /admin/kyc/{user_id}/review` deleting `document_data` on review).
- Added Redis/in-memory rate limiting (`backend/app/rate_limit.py`) and `is_blocked` checks on REST & WebSocket auth.

### Dashboards & Driver/Admin Foundation (DONE)
- **Rider Dashboard (`/`):** Discover (both Cab Pools & Driver Rides), My Rides, Host Cab Pool, Wallet, and **Profile & Vehicle Settings** (`ProfilePanel.tsx`, `PATCH /me`).
- **Cab Driver Dashboard (`/driver`):** Driver vehicle onboarding (`make_model`, `plate_number`, `color`, `seat_capacity`), KPIs, **Post Driver Ride** (`ride_mode: "DRIVER_RIDE"` with per-seat pricing, no seat splitting), `GET /driver/rides`, passenger booking accept/reject, ride start/complete, live chat, and SOS.
- **Admin Dashboard (`/admin`):** Protected by `role == "ADMIN"` (`ADMIN_EMAILS` env var in `backend/.env`), featuring KPIs (`GET /admin/stats`), **KYC Verification Queue** (`GET /admin/kyc/pending`, approve/reject + auto-delete ID doc), **User Management** (`GET /admin/users`, `POST /admin/users/{id}/block`), and **Platform Rides** (`GET /admin/rides`).
- **Verified:** `backend/tests/test_phase1_security.py` + `backend/tests/test_dashboards.py` — **9 passed**; `tsc --noEmit` — **0 errors**.

---

## Pending
- **Phase 2 (Remaining):** Google Sign-In server verification, HTTP-only secure cookies, logout endpoint, session expiry handling.
- **Phase 3:** Ride cancellation rules, cash/UPI payment recording UI, post-ride ratings & reviews (1 per booking).
- **Phase 4:** MapTiler Geocoding location search (replacing static `PLACES`), OSRM road routes/distance/duration, browser geolocation, live driver location during active rides.
- **Phase 5:** Unread chat counts, in-app notifications, SMTP email notifications.
- **Phase 6:** User report/block flows, expiring SOS/share links, Help / Privacy / Terms draft pages.
- **Phase 7:** Production Dockerfiles, healthchecks, and deployment runbook.

---

## How to Run Locally (MongoDB-Only, Without Docker)

1. **Configure `backend/.env`:**
   - Set `MONGODB_URL` to your MongoDB URI.
   - Set `ADMIN_EMAILS=your@email.com` to grant Admin Dashboard access on sign-in/register.
2. **Start Backend:**
   ```powershell
   cd c:\Users\ajmdh\Downloads\coride\backend
   .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
3. **Start Frontend:**
   ```powershell
   cd c:\Users\ajmdh\Downloads\coride\frontend
   npm run dev
   ```
4. **Dashboards:**
   - Rider: `http://localhost:3000/`
   - Driver: `http://localhost:3000/driver`
   - Admin: `http://localhost:3000/admin`
5. **Run Tests:**
   ```powershell
   cd c:\Users\ajmdh\Downloads\coride\backend
   .\.venv\Scripts\pytest.exe tests\test_phase1_security.py tests\test_dashboards.py -v
   ```
