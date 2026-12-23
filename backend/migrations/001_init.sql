-- CoRide schema: PostgreSQL 16 + PostGIS 3.4
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TYPE pool_type_enum      AS ENUM ('AIRPORT_DROP', 'AIRPORT_PICKUP', 'CITY_CORRIDOR', 'OUTSTATION');
CREATE TYPE gender_policy_enum  AS ENUM ('OPEN', 'WOMEN_ONLY', 'MEN_ONLY');
CREATE TYPE pool_status_enum    AS ENUM ('OPEN', 'PENDING_APPROVAL', 'LOCKED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED');
CREATE TYPE kyc_status_enum     AS ENUM ('PENDING', 'VERIFIED', 'REJECTED');
CREATE TYPE gender_enum         AS ENUM ('FEMALE', 'MALE', 'OTHER');
CREATE TYPE request_status_enum AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED', 'EXPIRED');
CREATE TYPE ledger_tx_type      AS ENUM ('PRE_AUTH_HOLD', 'CAPTURE', 'REFUND', 'PLATFORM_FEE');
CREATE TYPE safety_event_type   AS ENUM ('SOS_TRIGGERED', 'ROUTE_DEVIATION', 'CHECK_IN_MISSED');

-- 1. users -------------------------------------------------------------
CREATE TABLE users (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email            TEXT NOT NULL UNIQUE,
    password_hash    TEXT NOT NULL,
    full_name        TEXT NOT NULL,
    phone_masked     TEXT,                       -- e.g. +91-XXXXX-XX99 (raw phone is never stored)
    bio              TEXT,
    org_badge        TEXT,
    avatar_url       TEXT,
    avg_rating       NUMERIC(3,2) NOT NULL DEFAULT 5.00,
    completed_trips  INTEGER NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. kyc_verifications -------------------------------------------------
CREATE TABLE kyc_verifications (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          UUID NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    status           kyc_status_enum NOT NULL DEFAULT 'PENDING',
    verified_gender  gender_enum,
    kyc_token_hash   CHAR(64),                   -- SHA-256 only; no raw KYC data
    verified_at      TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 3. ride_pools --------------------------------------------------------
CREATE TABLE ride_pools (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id           UUID NOT NULL REFERENCES users(id),
    pool_type            pool_type_enum NOT NULL,
    gender_policy        gender_policy_enum NOT NULL DEFAULT 'OPEN',
    status               pool_status_enum NOT NULL DEFAULT 'OPEN',
    pickup_neighborhood  TEXT NOT NULL,
    drop_neighborhood    TEXT NOT NULL,
    pickup_h3_cell       TEXT NOT NULL,
    drop_h3_cell         TEXT NOT NULL,
    pickup_geom          GEOGRAPHY(POINT, 4326) NOT NULL,
    drop_geom            GEOGRAPHY(POINT, 4326) NOT NULL,
    window_start         TIMESTAMPTZ NOT NULL,
    window_end           TIMESTAMPTZ NOT NULL,
    flight_number        TEXT,
    flight_delay_mins    INTEGER NOT NULL DEFAULT 0,
    max_seats            INTEGER NOT NULL CHECK (max_seats BETWEEN 2 AND 6),
    occupied_seats       INTEGER NOT NULL DEFAULT 0,
    base_cab_fare_paise  BIGINT NOT NULL CHECK (base_cab_fare_paise > 0),
    per_seat_fare_paise  BIGINT NOT NULL DEFAULT 0,
    version              INTEGER NOT NULL DEFAULT 1,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (window_end > window_start),
    CHECK (occupied_seats BETWEEN 0 AND max_seats)
);
CREATE INDEX idx_pools_pickup_geom ON ride_pools USING GIST (pickup_geom);
CREATE INDEX idx_pools_drop_geom   ON ride_pools USING GIST (drop_geom);
CREATE INDEX idx_pools_match ON ride_pools (status, gender_policy, pickup_h3_cell, drop_h3_cell, window_start);

-- 4. pool_members ------------------------------------------------------
CREATE TABLE pool_members (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id            UUID NOT NULL REFERENCES ride_pools(id) ON DELETE CASCADE,
    user_id            UUID NOT NULL REFERENCES users(id),
    is_creator         BOOLEAN NOT NULL DEFAULT FALSE,
    exact_pickup_geom  GEOGRAPHY(POINT, 4326),
    seat_count         INTEGER NOT NULL DEFAULT 1 CHECK (seat_count > 0),
    joined_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, user_id)
);
CREATE INDEX idx_members_user ON pool_members (user_id);

-- 5. pool_requests -----------------------------------------------------
CREATE TABLE pool_requests (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id            UUID NOT NULL REFERENCES ride_pools(id) ON DELETE CASCADE,
    requester_id       UUID NOT NULL REFERENCES users(id),
    status             request_status_enum NOT NULL DEFAULT 'PENDING',
    exact_pickup_geom  GEOGRAPHY(POINT, 4326) NOT NULL,
    detour_eta_mins    NUMERIC(6,2) NOT NULL DEFAULT 0,
    approvals_needed   INTEGER NOT NULL DEFAULT 1,
    approvals_count    INTEGER NOT NULL DEFAULT 0,
    approved_by        UUID[] NOT NULL DEFAULT '{}',   -- guards against double-approval by one member
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (pool_id, requester_id)
);

-- 6. ledger_transactions (immutable) ----------------------------------
CREATE TABLE ledger_transactions (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id          UUID NOT NULL REFERENCES ride_pools(id),
    user_id          UUID NOT NULL REFERENCES users(id),
    tx_type          ledger_tx_type NOT NULL,
    amount_paise     BIGINT NOT NULL CHECK (amount_paise >= 0),   -- integer paise, never floats
    idempotency_key  TEXT NOT NULL UNIQUE,
    metadata         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_ledger_pool_user ON ledger_transactions (pool_id, user_id);

CREATE FUNCTION ledger_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'ledger_transactions is append-only';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_ledger_no_update BEFORE UPDATE OR DELETE ON ledger_transactions
    FOR EACH ROW EXECUTE FUNCTION ledger_immutable();

-- 7. chat_messages -----------------------------------------------------
CREATE TABLE chat_messages (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id     UUID NOT NULL REFERENCES ride_pools(id) ON DELETE CASCADE,
    sender_id   UUID NOT NULL REFERENCES users(id),
    body        TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_chat_pool_time ON chat_messages (pool_id, created_at);

-- 8. safety_events -----------------------------------------------------
CREATE TABLE safety_events (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pool_id       UUID NOT NULL REFERENCES ride_pools(id) ON DELETE CASCADE,
    triggered_by  UUID NOT NULL REFERENCES users(id),
    event_type    safety_event_type NOT NULL,
    location_geom GEOGRAPHY(POINT, 4326),
    share_token   TEXT UNIQUE,
    resolved      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_safety_pool ON safety_events (pool_id);
