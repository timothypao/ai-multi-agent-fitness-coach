-- Canonical training store — SQLite schema.
--
-- Design rules baked into this schema (see the plan for rationale):
--   * Set-level grain: one row per set in `strength_set` (no aggregation).
--   * Planned vs. performed: a single `is_planned` discriminator, NOT dual columns.
--   * Full provenance: every fact carries source / source_id / source_file.
--   * Overlapping sources are soft-linked (`session_link`), never merged.
--   * Units normalised inline (kg / m / s) with originals preserved.
--   * Exercise names stored raw; canonicalisation deferred to `exercise_map`.
--   * Rollups are VIEWS (derived), never baked aggregates.
--
-- Running this whole script is idempotent: every object is dropped first, so
-- `ingest.py` can rebuild the store from scratch on every run.

PRAGMA foreign_keys = ON;

-- Drop in dependency order (views + children before parents).
DROP VIEW  IF EXISTS v_bodyweight;
DROP VIEW  IF EXISTS v_nutrition_daily;
DROP TABLE IF EXISTS nutrition_entry;
DROP TABLE IF EXISTS daily_metrics;
DROP TABLE IF EXISTS note;
DROP TABLE IF EXISTS session_link;
DROP TABLE IF EXISTS cardio_detail;
DROP TABLE IF EXISTS strength_set;
DROP TABLE IF EXISTS session;
DROP TABLE IF EXISTS block;
DROP TABLE IF EXISTS program;
DROP TABLE IF EXISTS exercise_map;

-- ── Dimensions ───────────────────────────────────────────────────────────────

-- A program = one training-log file / mesocycle collection (Candito, Juggernaut,
-- 1st Marathon, …). Strava/MFP/Garmin sessions that belong to no explicit
-- program simply leave program_id NULL.
CREATE TABLE program (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    source_file  TEXT,
    program_type TEXT,          -- strength | running | hybrid | rehab | bodybuilding | unknown
    coach        TEXT,
    start_date   TEXT,          -- ISO date (approximate for filename-derived ranges)
    end_date     TEXT,
    notes        TEXT
);

-- A block = one sheet within a program file (a mesocycle / training block).
CREATE TABLE block (
    id          INTEGER PRIMARY KEY,
    program_id  INTEGER REFERENCES program(id),
    name        TEXT,           -- sheet name, e.g. 'Block 1 (VB)', 'Phase 3 5s'
    block_index INTEGER,        -- ordinal within the program
    week_offset INTEGER,        -- weeks from program start where this block begins
    focus       TEXT,
    notes       TEXT
);

-- ── Core: one row per training session (workout / activity) ───────────────────
CREATE TABLE session (
    id             INTEGER PRIMARY KEY,
    program_id     INTEGER REFERENCES program(id),
    block_id       INTEGER REFERENCES block(id),
    date           TEXT,                       -- ISO date (may be week-approximate)
    date_precision TEXT NOT NULL DEFAULT 'exact',  -- 'exact' | 'week'
    activity_type  TEXT,                        -- run | weight_training | walk | hike | swim | …
    name           TEXT,
    source         TEXT NOT NULL,               -- strava | sheets | garmin | mfp
    source_id      TEXT,                        -- deterministic id within the source
    source_file    TEXT,
    source_layout  TEXT,                        -- strava_csv | standard_block | candito | …
    is_planned     INTEGER NOT NULL DEFAULT 0,  -- session was prescribed, not performed
    duration_s     INTEGER,
    calories       REAL,
    relative_effort REAL,
    avg_hr         REAL,
    max_hr         REAL,
    -- Session-level strength totals (Strava provides only these, no per-set data).
    total_sets      REAL,
    total_reps      REAL,
    total_weight_kg REAL,
    notes          TEXT,
    -- Idempotency + dedup guard: a source can't emit the same id twice.
    UNIQUE (source, source_id)
);

-- One row per set, per phase. Logical key: (session_id, exercise_raw, set_index,
-- is_planned). Not enforced as UNIQUE because superset/warm-up rows legitimately
-- repeat; idempotency comes from the drop+recreate rebuild instead.
CREATE TABLE strength_set (
    id                 INTEGER PRIMARY KEY,
    session_id         INTEGER NOT NULL REFERENCES session(id),
    set_index          INTEGER NOT NULL,        -- 1-based set number within the exercise
    exercise_raw       TEXT NOT NULL,           -- verbatim from the source
    exercise_canonical TEXT,                    -- NULL now; filled later via exercise_map
    reps               REAL,                    -- reps for this set (planned or performed)
    weight_orig        REAL,
    unit_orig          TEXT,                    -- lb | kg | bw | plates | …
    weight_kg          REAL,                    -- canonical (NULL if unit not convertible)
    rpe                REAL,
    is_planned         INTEGER NOT NULL DEFAULT 0,  -- 1 = prescription, 0 = performance
    is_inferred_set    INTEGER NOT NULL DEFAULT 0,  -- exploded from 'NxM' shorthand
    raw_value          TEXT,                    -- original cell token(s) for re-derivation
    notes              TEXT
);

-- Cardio metrics live 1:1 with a session (only for run/walk/hike/… sessions).
CREATE TABLE cardio_detail (
    session_id        INTEGER PRIMARY KEY REFERENCES session(id),
    distance_m        REAL,
    distance_orig     REAL,
    unit_orig         TEXT,                     -- m | mi
    moving_time_s     INTEGER,
    elapsed_time_s    INTEGER,
    avg_pace_s_per_km REAL,
    avg_speed_ms      REAL,
    elevation_gain_m  REAL,
    elevation_loss_m  REAL,
    avg_cadence       REAL,
    avg_watts         REAL,
    gear              TEXT,
    raw_value         TEXT
);

-- ── Provenance bridges ────────────────────────────────────────────────────────

-- Soft-link between two sessions that describe the same real-world activity
-- across sources (never merged). e.g. a Strava run and its Garmin twin, or a
-- Strava session and the sheet that prescribed it.
CREATE TABLE session_link (
    id         INTEGER PRIMARY KEY,
    session_a  INTEGER NOT NULL REFERENCES session(id),
    session_b  INTEGER NOT NULL REFERENCES session(id),
    match_type TEXT,                            -- strava_sheets | garmin_strava | garmin_sheets
    matched_on TEXT,                            -- human-readable match keys
    confidence REAL
);

-- Freeform notes lifted into their own rows (the future semantic-search bridge).
-- Storage only this phase — no embeddings.
CREATE TABLE note (
    id          INTEGER PRIMARY KEY,
    entity_type TEXT NOT NULL,                  -- session | set | program | block | nutrition
    entity_id   INTEGER,
    date        TEXT,
    author      TEXT,                           -- self | coach | erika | …
    text        TEXT NOT NULL,
    source_file TEXT,
    source      TEXT
);

-- Deferred (created empty): raw->canonical exercise identity. On the roadmap,
-- not optional — populated in a dedicated later mapping step.
CREATE TABLE exercise_map (
    exercise_raw       TEXT PRIMARY KEY,
    exercise_canonical TEXT,
    movement_pattern   TEXT,
    equipment          TEXT,
    muscle_group       TEXT
);

-- ── Daily-grain sources (Garmin wellness + multi-source bodyweight) ───────────
-- Wide, one row per (date, source). Multi-source bodyweight = multiple rows,
-- never merged; reconciliation happens in v_bodyweight.
CREATE TABLE daily_metrics (
    id                 INTEGER PRIMARY KEY,
    date               TEXT NOT NULL,
    source             TEXT NOT NULL,           -- mfp | garmin | sheets | strava
    source_file        TEXT,
    bodyweight_kg      REAL,                     -- canonical
    bodyweight_orig    REAL,
    bodyweight_unit    TEXT,
    body_fat_pct       REAL,
    sleep_score        REAL,
    sleep_duration_s   INTEGER,
    resting_hr         REAL,
    hrv_ms             REAL,
    stress_avg         REAL,
    body_battery_high  REAL,
    body_battery_low   REAL,
    vo2max             REAL,
    training_readiness REAL,
    steps              INTEGER,
    raw_value          TEXT,
    UNIQUE (date, source)
);

-- ── Nutrition (MyFitnessPal) — meal grain (the export's finest resolution) ────
CREATE TABLE nutrition_entry (
    id             INTEGER PRIMARY KEY,
    date           TEXT NOT NULL,
    meal           TEXT,                         -- Breakfast | Lunch | Dinner | Snacks
    source         TEXT NOT NULL DEFAULT 'mfp',
    source_file    TEXT,
    calories       REAL,
    fat_g          REAL,
    sat_fat_g      REAL,
    poly_fat_g     REAL,
    mono_fat_g     REAL,
    trans_fat_g    REAL,
    cholesterol_mg REAL,
    sodium_mg      REAL,
    potassium_mg   REAL,
    carbs_g        REAL,
    fiber_g        REAL,
    sugar_g        REAL,
    protein_g      REAL,
    vitamin_a      REAL,
    vitamin_c      REAL,
    calcium        REAL,
    iron           REAL,
    note           TEXT,
    raw_value      TEXT,
    UNIQUE (date, meal, source)
);

-- ── Derived rollups (VIEWS, not baked aggregates) ─────────────────────────────

-- Daily nutrition totals + a logging-completeness flag. Incompletely-logged days
-- read as artificially low-calorie, so `is_complete` lets consumers exclude /
-- down-weight them (a flag, like date_precision — never a deletion).
CREATE VIEW v_nutrition_daily AS
SELECT
    date,
    SUM(calories)  AS calories,
    SUM(protein_g) AS protein_g,
    SUM(carbs_g)   AS carbs_g,
    SUM(fat_g)     AS fat_g,
    SUM(fiber_g)   AS fiber_g,
    SUM(sugar_g)   AS sugar_g,
    SUM(sodium_mg) AS sodium_mg,
    COUNT(*)       AS logged_meal_count,
    CASE WHEN COUNT(*) >= 3 AND SUM(calories) >= 1200 THEN 1 ELSE 0 END AS is_complete
FROM nutrition_entry
GROUP BY date;

-- Multi-source bodyweight reconciliation WITHOUT merging. Preferred value uses
-- source priority MFP > Garmin > Sheets (MFP is the manually-entered upstream;
-- Garmin syncs *from* MFP, so a Garmin weight is a downstream copy). All raw
-- per-source values remain visible, plus the spread for QA.
CREATE VIEW v_bodyweight AS
SELECT
    date,
    COALESCE(
        MAX(CASE WHEN source = 'mfp'    THEN bodyweight_kg END),
        MAX(CASE WHEN source = 'garmin' THEN bodyweight_kg END),
        MAX(CASE WHEN source = 'sheets' THEN bodyweight_kg END)
    ) AS bodyweight_kg,
    CASE
        WHEN MAX(CASE WHEN source = 'mfp'    THEN bodyweight_kg END) IS NOT NULL THEN 'mfp'
        WHEN MAX(CASE WHEN source = 'garmin' THEN bodyweight_kg END) IS NOT NULL THEN 'garmin'
        WHEN MAX(CASE WHEN source = 'sheets' THEN bodyweight_kg END) IS NOT NULL THEN 'sheets'
    END AS preferred_source,
    MAX(CASE WHEN source = 'mfp'    THEN bodyweight_kg END) AS bw_mfp,
    MAX(CASE WHEN source = 'garmin' THEN bodyweight_kg END) AS bw_garmin,
    MAX(CASE WHEN source = 'sheets' THEN bodyweight_kg END) AS bw_sheets,
    GROUP_CONCAT(DISTINCT source)               AS sources_present,
    MAX(bodyweight_kg) - MIN(bodyweight_kg)     AS max_source_delta_kg
FROM daily_metrics
WHERE bodyweight_kg IS NOT NULL
GROUP BY date;
