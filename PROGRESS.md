# CoRide — Production Migration Progress

## Stack
- **Backend:** FastAPI, MongoDB (`pymongo` async), built-in in-memory pub/sub & locks (or Redis when `REDIS_URL` is set), WebSockets
- **Frontend:** Next.js 14 (App Router), Tailwind CSS, Framer Motion, Leaflet + MapTiler + OSRM

---

## Completed

### Phase 1: Security & Dummy Data Removal (DONE)
- Removed PostgreSQL (`001_init.sql`, `postgres` service), `seed.py`, `MockFlightProvider`, fake GPS loops, and demo accounts.
- Startup validation for `MONGODB_URL` and strong `JWT_SECRET` (>= 32 chars).
- Admin-reviewed KYC (`POST /kyc/submit`, `POST /admin/kyc/{user_id}/review` deleting ID docs after review).

### Phase 2 & 3: Google Sign-In, Secure Cookies, Dashboards, Direct Payments & Edge Cases (DONE)
- **Google Sign-In & Security (`backend/app/main.py`, `security.py`, `rate_limit.py`, `AuthCard.tsx`):**
  - Server-verified Google Identity Services (`POST /auth/google`) identifying users by `sub`.
  - Safe linking: auto-links verified `@gmail.com`/Google Workspace accounts (disables old password + revokes old sessions); non-Gmail custom domains require password verification (`409 LINK_PASSWORD_REQUIRED`).
  - Admin privilege requires BOTH `email in ADMIN_EMAILS` AND verified Google Sign-In; startup audit demotes unverified admins.
  - HttpOnly `coride_access` & `coride_refresh` cookies, double-submit `coride_csrf` (`X-CSRF-Token`), `/auth/refresh` rotation, `/auth/logout`.
  - Fixed login rate-limit bypass (IP-keyed only).
  - WebSocket single-use ticket (`POST /auth/ws-ticket` -> `?ticket=...`); no JWT in WebSocket URLs.
  - Fernet-encrypted phone storage (`phone_encrypted`), collected post-Google signup (`needs_phone`), revealed only to confirmed ride members.
- **Direct Payments (`PaymentDueService`, `PaymentsPanel.tsx`):**
  - Replaced fake hold/capture/refund ledger & Wallet tab with **Payments** (Cash / UPI, whole rupees, no gateway/platform fee).
  - UPI QR code (`qrcode`), copyable UPI ID, amount (no `upi://` pay button).
  - States: `DUE` → `MARKED_PAID` → `CONFIRMED`, plus `DISPUTED` and `WAIVED` (payee can confirm Cash directly).
  - Fares lock on `/start`, dues created once on `/complete`, and unmarked dues > 24h block new ride requests (`402`).
- **Real Maps & Edge Cases:**
  - Removed hardcoded `PLACES`; added MapTiler Geocoding autocomplete + geolocation (`PlaceInput.tsx`) and OSRM road route preview.
  - Added leave ride (`/leave`), cancel ride (`/cancel`), no-show (`/no-show/{id}`), live driver location (`/location` during `IN_PROGRESS` only), post-ride ratings (`/ratings`), SOS `112` + emergency contact + 24h expiring `/track/{token}` (`410`).
  - Past departure rejection, stale ride/request auto-expiry, overlapping booking guard, approval count recalculation.
- **Verified:** `pytest` (13 passed across `test_phase1_security.py`, `test_dashboards.py`, `test_google_payments_edge_cases.py`), `tsc --noEmit` (0 errors).

---

## Pending
- **Phase 4:** In-app notifications & free SMTP email notifications, user report/block flows, Help / Privacy / Terms draft pages, production Dockerfiles & deployment runbook.

---

## How to Run Locally (MongoDB-Only, Without Docker)

1. **Configure `backend/.env`:**
   - Set `MONGODB_URL` to your MongoDB URI.
   - `GOOGLE_CLIENT_ID` & `GOOGLE_CLIENT_SECRET` are configured; set `ADMIN_EMAILS=your@gmail.com` for Admin access (requires Google Sign-In).
2. **Configure `frontend/.env`:**
   - `NEXT_PUBLIC_API_URL=http://localhost:8000`
   - `NEXT_PUBLIC_MAPTILER_KEY` & `NEXT_PUBLIC_GOOGLE_CLIENT_ID`
3. **Start Backend & Frontend:**
   ```powershell
   cd c:\Users\ajmdh\Downloads\coride\backend
   .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
   ```powershell
   cd c:\Users\ajmdh\Downloads\coride\frontend
   npm run dev
   ```
4. **Run Tests:**
   ```powershell
   cd c:\Users\ajmdh\Downloads\coride\backend
   .\.venv\Scripts\pytest.exe tests\test_phase1_security.py tests\test_dashboards.py tests\test_google_payments_edge_cases.py -v
   ```
