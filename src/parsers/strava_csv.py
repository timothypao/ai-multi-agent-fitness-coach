"""Strava ``activities.csv`` -> SessionRec (+ cardio_detail, notes).

Strava is the clean spine of the store: one tidy row per activity, 2023-03 →
2026-07. It carries no per-set strength detail (only session totals), so Weight
Training rows produce a session with total_sets/total_reps but no strength_set
children — the per-set history comes from the Excel logs instead.

Column notes (the CSV has pandas-renamed duplicates; we pick the authoritative
one): Distance.1 is metres (Distance is rounded km); Elapsed/Moving Time are
seconds; Average Speed is m/s; Activity Gear holds the shoe/bike name.
"""
from __future__ import annotations

import math
from typing import List, Optional

import pandas as pd

from .. import paths, units
from ..records import CardioDetailRec, NoteRec, SessionRec

SOURCE = "strava"
LAYOUT = "strava_csv"

# Strava types that are distance/duration based -> get a cardio_detail row.
_CARDIO_TYPES = {
    "run", "walk", "hike", "ride", "e_bike_ride", "swim", "rowing",
    "stair_stepper", "stand_up_paddling", "alpine_ski",
}


def _num(v) -> Optional[float]:
    """CSV cell -> float or None (pandas uses NaN for blanks)."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _int(v) -> Optional[int]:
    f = _num(v)
    return int(round(f)) if f is not None else None


def _str(v) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    s = str(v).strip()
    return s or None


def _norm_type(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    return raw.strip().lower().replace(" ", "_").replace("-", "_")


def parse(csv_path=None) -> List[SessionRec]:
    csv_path = csv_path or paths.STRAVA_ACTIVITIES_CSV
    df = pd.read_csv(csv_path)
    source_file = str(csv_path.name if hasattr(csv_path, "name") else csv_path)

    sessions: List[SessionRec] = []
    for _, row in df.iterrows():
        activity_id = _int(row.get("Activity ID"))
        if activity_id is None:
            continue
        atype = _norm_type(_str(row.get("Activity Type")))

        distance_m = _num(row.get("Distance.1"))
        avg_speed = _num(row.get("Average Speed"))

        # Build cardio detail for distance-based activities.
        cardio: Optional[CardioDetailRec] = None
        if atype in _CARDIO_TYPES and (distance_m or avg_speed):
            cardio = CardioDetailRec(
                distance_m=distance_m,
                distance_orig=distance_m,
                unit_orig="m",
                moving_time_s=_int(row.get("Moving Time")),
                elapsed_time_s=_int(row.get("Elapsed Time")),
                avg_pace_s_per_km=units.speed_ms_to_pace_s_per_km(avg_speed),
                avg_speed_ms=avg_speed,
                elevation_gain_m=_num(row.get("Elevation Gain")),
                elevation_loss_m=_num(row.get("Elevation Loss")),
                avg_cadence=_num(row.get("Average Cadence")),
                avg_watts=_num(row.get("Average Watts")),
                gear=_str(row.get("Activity Gear")),
                raw_value=None,
            )

        # Freeform text -> note rows (the semantic-search bridge).
        notes: List[NoteRec] = []
        for col, author in (("Activity Description", "self"), ("Activity Private Note", "self")):
            txt = _str(row.get(col))
            if txt:
                notes.append(NoteRec(text=txt, entity_type="session", author=author))

        sessions.append(
            SessionRec(
                date=units.strava_date_only(_str(row.get("Activity Date"))),
                date_precision="exact",
                activity_type=atype,
                name=_str(row.get("Activity Name")),
                source=SOURCE,
                source_id=str(activity_id),
                source_file=source_file,
                source_layout=LAYOUT,
                is_planned=False,
                duration_s=_int(row.get("Moving Time")) or _int(row.get("Elapsed Time")),
                calories=_num(row.get("Calories")),
                relative_effort=_num(row.get("Relative Effort")),
                avg_hr=_num(row.get("Average Heart Rate")),
                max_hr=_num(row.get("Max Heart Rate")),
                total_sets=_num(row.get("Total Sets")),
                total_reps=_num(row.get("Total Reps")),
                total_weight_kg=units.lb_to_kg(_num(row.get("Total Weight Lifted"))),
                cardio=cardio,
                note_recs=notes,
            )
        )
    return sessions
