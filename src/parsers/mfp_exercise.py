"""MyFitnessPal ``Exercise-Summary`` — deliberately NOT mapped into the store.

Decision (locked with the user): MFP's exercise log is a coarse 4th exercise
source (calories/minutes, mostly-empty sets/reps) that overlaps Strava / Garmin
/ Sheets, all of which are finer and authoritative. Ingesting it would create
noisy near-duplicate sessions, so it is raw-capture only.

The raw CSV already lives untouched under ``MyFitnessPal Export/`` — that IS the
raw capture. This module exists so the decision is discoverable in code and so
QA can report the row count without the data entering the canonical schema.
"""
from __future__ import annotations

import pandas as pd

from .. import paths


def row_count(csv_path=None) -> int:
    csv_path = csv_path or paths.MFP_EXERCISE_CSV
    if not csv_path.exists():
        return 0
    return len(pd.read_csv(csv_path))
