"""Soft-links sessions describing the same real-world activity across sources.

Never merges rows — every match is recorded in ``session_link`` alongside both
original sessions, so planned-vs-actual and per-source provenance stay intact.
Also upgrades week-precision Sheets sessions to 'exact' when a Strava twin is
found (the whole point of anchoring by filename + week/day offset in the first
place — a Strava match gives us the real date).

Two passes:
  * strava_sheets: date-proximity + activity-type match (loose, since Sheets
    dates are only ever approximate for week/day-labelled layouts).
  * garmin_strava: designed for when the Garmin export lands (Strava activities
    sync FROM Garmin, so the twin sessions share near-identical start times) —
    not run yet; see ``match_garmin_strava`` docstring.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

# Sheets sessions are frequently off by a day or two even at 'exact' precision
# (log entry vs. actual training day), and by up to half the ambiguity window
# at 'week' precision. This window is intentionally generous for 'week' rows.
_EXACT_WINDOW_DAYS = 1
_WEEK_WINDOW_DAYS = 4


def _parse_date(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def match_strava_sheets(conn: sqlite3.Connection) -> int:
    """Link Sheets sessions to same-day(ish), same-type Strava sessions.

    Matching key: |date_a - date_b| within the precision-appropriate window AND
    same normalised activity_type (weight_training<->weight_training,
    run<->run/hybrid). Confidence reflects date proximity and precision.
    """
    strava_rows = conn.execute(
        "SELECT id, date, activity_type FROM session WHERE source='strava'"
    ).fetchall()
    sheets_rows = conn.execute(
        "SELECT id, date, date_precision, activity_type FROM session WHERE source='sheets'"
    ).fetchall()

    # Index Strava sessions by activity_type for faster candidate lookup.
    by_type: Dict[str, List[Tuple[int, datetime]]] = {}
    for r in strava_rows:
        d = _parse_date(r["date"])
        if d is None:
            continue
        by_type.setdefault(r["activity_type"], []).append((r["id"], d))

    def compatible_types(t: str) -> List[str]:
        if t in ("weight_training", "hybrid"):
            return ["weight_training", "hybrid"]
        if t in ("run", "hybrid"):
            return ["run", "hybrid"]
        return [t]

    links = 0
    upgraded = 0
    for sr in sheets_rows:
        sheet_date = _parse_date(sr["date"])
        if sheet_date is None:
            continue
        window = _EXACT_WINDOW_DAYS if sr["date_precision"] == "exact" else _WEEK_WINDOW_DAYS

        best: Optional[Tuple[int, float, datetime]] = None  # (strava_id, delta_days, strava_date)
        for t in compatible_types(sr["activity_type"] or ""):
            for strava_id, sdate in by_type.get(t, []):
                delta = abs((sheet_date - sdate).total_seconds()) / 86400.0
                if delta <= window and (best is None or delta < best[1]):
                    best = (strava_id, delta, sdate)

        if best is None:
            continue
        strava_id, delta_days, strava_date = best
        confidence = round(max(0.0, 1.0 - delta_days / (window + 1)), 3)
        conn.execute(
            "INSERT INTO session_link (session_a, session_b, match_type, matched_on, confidence) "
            "VALUES (?, ?, 'strava_sheets', ?, ?)",
            (sr["id"], strava_id, f"date_delta_days={delta_days:.2f}", confidence),
        )
        links += 1

        # Upgrade week-precision Sheets sessions once we have a confident match.
        if sr["date_precision"] == "week" and confidence >= 0.5:
            conn.execute(
                "UPDATE session SET date = ?, date_precision = 'exact' WHERE id = ?",
                (strava_date.date().isoformat(), sr["id"]),
            )
            upgraded += 1

    conn.commit()
    return links, upgraded


def match_garmin_strava(conn: sqlite3.Connection) -> int:
    """Tight Garmin<->Strava pass — NOT runnable until the Garmin export lands.

    Designed match: |start_time_a - start_time_b| <= 120s AND same
    activity_type AND distance within ~2%. Because Strava activities sync FROM
    Garmin, this should be a near-1:1 match (expect >90% link rate). Garmin
    sessions with no Strava twin fall through to match_strava_sheets for a
    Garmin<->Sheets pass (reusing the same function, source='garmin').
    """
    has_garmin = conn.execute(
        "SELECT COUNT(*) c FROM session WHERE source='garmin'"
    ).fetchone()["c"]
    if not has_garmin:
        return 0
    raise NotImplementedError(
        "Garmin export not yet ingested — see plan's Garmin extension section "
        "for the exact match logic to implement once data lands."
    )


def run_all(conn: sqlite3.Connection) -> None:
    links, upgraded = match_strava_sheets(conn)
    print(f"  crosswalk  : strava<->sheets {links} links, {upgraded} sheets sessions upgraded to exact date")
    match_garmin_strava(conn)  # no-op until Garmin data exists
