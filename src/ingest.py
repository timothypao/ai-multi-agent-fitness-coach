"""Pipeline entry point: rebuild the canonical store from all available sources.

Idempotent: drops + recreates every table on each run (schema.sql leads with
DROP statements), so re-running after fixing a parser yields a clean store with
no duplicate rows.

Run with:  python -m src.ingest
"""
from __future__ import annotations

import sqlite3
import time
from typing import List

from . import canonicalize, crosswalk, db, paths
from .parsers import mfp_exercise, mfp_measurement, mfp_nutrition, sheets, strava_csv


def _log(msg: str) -> None:
    print(msg, flush=True)


def ingest_strava(conn: sqlite3.Connection) -> None:
    if not paths.STRAVA_ACTIVITIES_CSV.exists():
        _log("  strava     : SKIP (activities.csv not found)")
        return
    sessions = strava_csv.parse()
    n = db.load_sessions(conn, sessions)
    _log(f"  strava     : {n} sessions")


def ingest_mfp(conn: sqlite3.Connection) -> None:
    if paths.MFP_MEASUREMENT_CSV.exists():
        n = db.load_daily_metrics(conn, mfp_measurement.parse())
        _log(f"  mfp weight : {n} daily bodyweight rows")
    else:
        _log("  mfp weight : SKIP (measurement CSV not found)")

    if paths.MFP_NUTRITION_CSV.exists():
        n = db.load_nutrition(conn, mfp_nutrition.parse())
        _log(f"  mfp food   : {n} meal rows")
    else:
        _log("  mfp food   : SKIP (nutrition CSV not found)")

    # Exercise log is raw-capture only (see mfp_exercise docstring).
    _log(f"  mfp exercise: {mfp_exercise.row_count()} rows (raw-capture only, not ingested)")


def ingest_sheets(conn: sqlite3.Connection) -> None:
    if not paths.SHEETS_DIR.exists():
        _log("  sheets     : SKIP (folder not found)")
        return
    sessions, skipped = sheets.parse_all(paths.SHEETS_DIR)
    n = db.load_sessions(conn, sessions)
    _log(f"  sheets     : {n} sessions from training logs")
    for note in skipped:
        _log(f"               - skipped {note}")


def main() -> None:
    t0 = time.time()
    paths.DATA_DIR.mkdir(exist_ok=True)
    paths.INTERIM_DIR.mkdir(exist_ok=True)

    _log(f"Rebuilding canonical store at {paths.CANONICAL_DB}")
    conn = db.connect()
    db.build_schema(conn)

    _log("Ingesting sources:")
    ingest_strava(conn)
    ingest_sheets(conn)
    ingest_mfp(conn)
    # Garmin ingestion (parsers + crosswalk pass) is wired in once its export lands.

    _log("Linking sources:")
    crosswalk.run_all(conn)

    _log("Canonicalising main lifts (exercise_map seed):")
    n_map = canonicalize.seed_main_lifts(conn)
    _log(f"  exercise_map: {n_map} raw->canonical rows")

    conn.close()
    _log(f"Done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
