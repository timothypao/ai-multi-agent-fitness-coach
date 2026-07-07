"""Central path configuration.

We deliberately do NOT move the raw exports out of their original folders — that
620 MB of training history is irreplaceable, so the pipeline reads the exports
*in place* and only ever writes to ``data/``. If the raw folders are ever
reorganised, this is the single file to update.
"""
from __future__ import annotations

from pathlib import Path

# Project root = parent of this file's parent (…/src/paths.py -> project root).
ROOT = Path(__file__).resolve().parent.parent

# ── Outputs (the only things the pipeline writes) ────────────────────────────
DATA_DIR = ROOT / "data"
INTERIM_DIR = DATA_DIR / "interim"          # per-parser CSV dumps for QA
CANONICAL_DB = DATA_DIR / "canonical.db"    # the canonical SQLite store
SCHEMA_SQL = ROOT / "src" / "schema.sql"

# ── Raw sources (read-only, in their original locations) ─────────────────────
STRAVA_DIR = ROOT / "Strava Export 7_6_2026"
STRAVA_ACTIVITIES_CSV = STRAVA_DIR / "activities.csv"

SHEETS_DIR = ROOT / "Google Sheets Training Logs"

MFP_DIR = ROOT / "MyFitnessPal Export" / "File-Export-2020-04-25-to-2026-07-06"
MFP_NUTRITION_CSV = MFP_DIR / "Nutrition-Summary-2020-04-25-to-2026-07-06.csv"
MFP_MEASUREMENT_CSV = MFP_DIR / "Measurement-Summary-2020-04-25-to-2026-07-06.csv"
MFP_EXERCISE_CSV = MFP_DIR / "Exercise-Summary-2020-04-25-to-2026-07-06.csv"

# Garmin export has not arrived yet (~24h async). Filled in on arrival.
GARMIN_DIR = ROOT / "Garmin Export"
