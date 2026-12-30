-- =====================================================================
-- 01_schema.sql — Ethiopian Market Price Monitor
-- CS2030 Database Systems, Fall 2026 — Section B, Group 2
-- Series under study: Onions (1 KG), Retail, ETB, priceflag = actual,
-- January–December 2025, markets Asayta (1831) and Shahigubi (9129).
--
-- Run as the database owner inside the (empty) database monitor_db.
-- Every object created here is owned by role monitor_owner.
-- =====================================================================

-- ---------------------------------------------------------------------
-- import_batch: provenance of every load. One row per imported file.
-- One row = one file loaded into the database in one importer run.
-- ---------------------------------------------------------------------
CREATE TABLE import_batch (
    batch_id      serial       PRIMARY KEY,
    source_file   text         NOT NULL,
    sha256        char(64)     NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    imported_at   timestamptz  NOT NULL DEFAULT now(),
    loaded_rows   integer      NOT NULL DEFAULT 0 CHECK (loaded_rows   >= 0),
    rejected_rows integer      NOT NULL DEFAULT 0 CHECK (rejected_rows >= 0),
    note          text
);

-- ---------------------------------------------------------------------
-- market: directory of the 327 WFP markets (wfp_markets_eth.csv).
-- One row = one market with its administrative area and coordinates.
-- Optional fields that are blank in the source are stored as NULL
-- (e.g. market 3060 Bichena has no admin area or coordinates).
-- ---------------------------------------------------------------------
CREATE TABLE market (
    market_id    integer       PRIMARY KEY,           -- source ID kept as-is
    market_name  text          NOT NULL,
    country_iso3 char(3)       NOT NULL DEFAULT 'ETH',
    admin1       text,                                -- region, NULL if missing
    admin2       text,                                -- zone,   NULL if missing
    latitude     numeric(9,6)  CHECK (latitude  IS NULL OR (latitude  BETWEEN  -90 AND  90)),
    longitude    numeric(9,6)  CHECK (longitude IS NULL OR (longitude BETWEEN -180 AND 180))
);

-- ---------------------------------------------------------------------
-- commodity: catalogue of commodity IDs (name is stable per ID).
-- One row = one commodity ID with its category and display name.
-- NOTE: the unit is NOT stored here on purpose — in the WFP snapshot a
-- few commodity IDs appear with two units (e.g. Sorghum (white) in
-- KG and 100 KG), so the unit belongs to the observation (see below).
-- ---------------------------------------------------------------------
CREATE TABLE commodity (
    commodity_id   integer PRIMARY KEY,               -- source ID kept as-is
    category       text    NOT NULL,
    commodity_name text    NOT NULL
);

-- ---------------------------------------------------------------------
-- price_observation: one row = one price record of the WFP snapshot.
-- Natural key (candidate key): market_id, commodity_id, unit, obs_date,
-- price_flag, price_type, currency — exactly the filters that define a
-- "price series" in the assignment. price >= 0; a missing price is the
-- absence of a row, never a zero.
-- ---------------------------------------------------------------------
CREATE TABLE price_observation (
    price_id     bigserial      PRIMARY KEY,
    market_id    integer        NOT NULL REFERENCES market(market_id),
    commodity_id integer        NOT NULL REFERENCES commodity(commodity_id),
    unit         text           NOT NULL,
    obs_date     date           NOT NULL,
    price_flag   text           NOT NULL,             -- 'actual' | 'aggregate' | 'actual,aggregate'
    price_type   text           NOT NULL,             -- 'Retail' | 'Wholesale'
    currency     char(3)        NOT NULL,
    price        numeric(14,2)  NOT NULL CHECK (price >= 0),
    usd_price    numeric(14,2)  CHECK (usd_price IS NULL OR usd_price >= 0),
    batch_id     integer        NOT NULL REFERENCES import_batch(batch_id),
    CONSTRAINT uq_observation_natural_key
        UNIQUE (market_id, commodity_id, unit, obs_date, price_flag, price_type, currency),
    CONSTRAINT chk_obs_month CHECK (obs_date >= DATE '2000-01-01')
);
CREATE INDEX idx_price_market_date
    ON price_observation (market_id, obs_date);

-- ---------------------------------------------------------------------
-- review_case: one row = one review case opened on one observation.
-- At most ONE OPEN case per observation (partial unique index below);
-- closed history is kept: the database stores every case together with
-- its decision. Review actions never modify price_observation.
-- ---------------------------------------------------------------------
CREATE TABLE review_case (
    case_id         bigserial   PRIMARY KEY,
    price_id        bigint      NOT NULL REFERENCES price_observation(price_id),
    status          text        NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open', 'resolved')),
    priority        text        NOT NULL DEFAULT 'normal'
                    CHECK (priority IN ('normal', 'high')),
    filed_reason    text        NOT NULL,
    filed_by        text        NOT NULL,
    filed_at        timestamptz NOT NULL DEFAULT now(),
    decision        text        CHECK (decision IN ('Keep', 'Follow up', 'Insufficient evidence')),
    decision_reason text,
    resolved_by     text,
    resolved_at     timestamptz,
    -- a case is either open (no decision yet) or fully resolved
    CONSTRAINT chk_case_state CHECK (
        (status = 'open'     AND decision IS NULL AND resolved_by IS NULL AND resolved_at IS NULL)
     OR (status = 'resolved' AND decision IS NOT NULL AND resolved_by IS NOT NULL AND resolved_at IS NOT NULL)
    ),
    CONSTRAINT chk_resolved_reason CHECK (status = 'open' OR decision_reason IS NOT NULL)
);
-- "Allow only one open case for each observation":
CREATE UNIQUE INDEX uq_one_open_case_per_observation
    ON review_case (price_id) WHERE status = 'open';
-- review queue: high priority first, oldest first within a priority
CREATE INDEX idx_queue_order
    ON review_case ((CASE priority WHEN 'high' THEN 0 ELSE 1 END), filed_at)
    WHERE status = 'open';

-- ---------------------------------------------------------------------
-- case_audit: one row = one audit event of a review case. Written ONLY
-- by the audit trigger (SECURITY DEFINER), so resolutions made outside
-- the application are audited too and application roles cannot forge
-- or alter audit records. No UPDATE/DELETE grants exist on this table.
-- ---------------------------------------------------------------------
CREATE TABLE case_audit (
    audit_id  bigserial   PRIMARY KEY,
    case_id   bigint      NOT NULL REFERENCES review_case(case_id),
    action    text        NOT NULL CHECK (action IN ('FILED', 'RESOLVED')),
    actor     text        NOT NULL,
    acted_at  timestamptz NOT NULL DEFAULT now(),
    detail    text
);

-- ---------------------------------------------------------------------
-- app_user: directory of application users for the CLI login.
-- ---------------------------------------------------------------------
CREATE TABLE app_user (
    username     text PRIMARY KEY,
    display_name text NOT NULL,
    role_name    text NOT NULL CHECK (role_name IN ('analyst', 'reviewer', 'importer'))
);
