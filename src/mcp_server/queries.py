"""Read-only query layer over canonical.db — the substance behind the MCP tools.

Pure functions returning plain dicts (JSON-ready). No MCP or model imports, so
these are unit-testable directly and reusable by anything (the MCP server, the
stall-validation script, a future Phase-4 host). Every function that takes an
exercise name reports `matched_exercise_names`, because names are raw and
uncanonicalised (`exercise_map` is empty) — a bare "squat" aggregates 15+
variants, and grounding is dishonest if the caller can't see what was merged.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import List, Optional

from .. import db
from . import progression

_WEEK_PRECISION_CUTOFF = "2023-03-11"  # Strava starts here; pre-2023 is often week-precision


def _match_names(conn: sqlite3.Connection, exercise: str) -> List[str]:
    """Distinct exercise_raw values that substring-match `exercise` (case-insensitive)."""
    rows = conn.execute(
        "SELECT DISTINCT exercise_raw FROM strength_set "
        "WHERE lower(exercise_raw) LIKE '%' || lower(?) || '%' "
        "ORDER BY exercise_raw",
        (exercise,),
    ).fetchall()
    return [r["exercise_raw"] for r in rows]


def _match_note(names: List[str], exercise: str) -> str:
    return (
        f"Substring match on raw names; exercise_map is empty, so '{exercise}' "
        f"aggregates {len(names)} raw exercise name(s)."
    )


def _date_clause(start_date, end_date, col="s.date"):
    clause, params = "", []
    if start_date:
        clause += f" AND {col} >= ?"
        params.append(start_date)
    if end_date:
        clause += f" AND {col} <= ?"
        params.append(end_date)
    return clause, params


# ── Tool 1: get_exercise_history ─────────────────────────────────────────────
def get_exercise_history(
    conn: sqlite3.Connection, exercise: str,
    start_date: Optional[str] = None, end_date: Optional[str] = None,
) -> dict:
    names = _match_names(conn, exercise)
    if not names:
        return {
            "query": {"exercise": exercise, "start_date": start_date, "end_date": end_date},
            "matched_exercise_names": [], "match_note": _match_note(names, exercise),
            "sessions": [], "session_count": 0,
            "flags": [f"no logged sets match '{exercise}' — nothing to program from"],
        }

    placeholders = ",".join("?" for _ in names)
    date_sql, date_params = _date_clause(start_date, end_date)
    rows = conn.execute(
        f"""
        SELECT st.session_id, s.date, s.date_precision, s.source, s.source_layout,
               p.name AS program, b.name AS block,
               st.set_index, st.exercise_raw, st.reps, st.weight_kg, st.rpe,
               st.is_planned, st.raw_value
        FROM strength_set st
        JOIN session s ON s.id = st.session_id
        LEFT JOIN program p ON p.id = s.program_id
        LEFT JOIN block b ON b.id = s.block_id
        WHERE st.exercise_raw IN ({placeholders}) {date_sql}
        ORDER BY s.date, st.session_id, st.is_planned, st.set_index
        """,
        (*names, *date_params),
    ).fetchall()

    sessions: dict = {}
    week_precision = 0
    for r in rows:
        sid = r["session_id"]
        if sid not in sessions:
            if r["date_precision"] == "week":
                week_precision += 1
            sessions[sid] = {
                "session_id": sid, "date": r["date"], "date_precision": r["date_precision"],
                "source": r["source"], "source_layout": r["source_layout"],
                "program": r["program"], "block": r["block"],
                "performed": [], "planned": [],
            }
        setrow = {
            "set_index": r["set_index"], "exercise_raw": r["exercise_raw"],
            "reps": r["reps"], "weight_kg": r["weight_kg"], "rpe": r["rpe"],
        }
        if r["is_planned"]:
            sessions[sid]["planned"].append(setrow)
        else:
            setrow["raw_value"] = r["raw_value"]
            sessions[sid]["performed"].append(setrow)

    ordered = sorted(sessions.values(), key=lambda s: (s["date"] or "", s["session_id"]))
    flags = []
    if week_precision:
        flags.append(f"{week_precision} session(s) are week-precision (pre-2023 anchoring)")
    return {
        "query": {"exercise": exercise, "start_date": start_date, "end_date": end_date},
        "matched_exercise_names": names, "match_note": _match_note(names, exercise),
        "sessions": ordered, "session_count": len(ordered), "flags": flags,
    }


# ── Tool 2: get_progression ──────────────────────────────────────────────────
def _performed_top_rows(conn, names, start_date, end_date) -> List[dict]:
    placeholders = ",".join("?" for _ in names)
    date_sql, date_params = _date_clause(start_date, end_date)
    rows = conn.execute(
        f"""
        SELECT st.session_id, s.date, s.date_precision, st.reps, st.weight_kg, st.rpe
        FROM strength_set st
        JOIN session s ON s.id = st.session_id
        WHERE st.is_planned = 0 AND st.weight_kg IS NOT NULL AND st.reps IS NOT NULL
          AND st.exercise_raw IN ({placeholders}) {date_sql}
        """,
        (*names, *date_params),
    ).fetchall()
    return [dict(r) for r in rows]


def _canonical_resolve(conn, names):
    """Given substring-matched raw names, resolve to a canonical barbell family if
    any match one. Returns (canonical_lifts, analysis_names, excluded_variants).

    When a canonical family is found, the analysis uses the FULL family (all raw
    names mapped to that canonical, even ones the substring missed across eras) —
    and drops the machine/DB/accessory variants that merely happened to substring-
    match. When nothing is canonicalised, analysis falls back to the raw matches.
    """
    if not names:
        return [], [], []
    placeholders = ",".join("?" for _ in names)
    canon = [
        r["exercise_canonical"] for r in conn.execute(
            f"SELECT DISTINCT exercise_canonical FROM exercise_map "
            f"WHERE exercise_raw IN ({placeholders}) AND exercise_canonical IS NOT NULL",
            names,
        )
    ]
    if not canon:
        return [], list(names), []
    cph = ",".join("?" for _ in canon)
    family = [
        r["exercise_raw"] for r in conn.execute(
            f"SELECT exercise_raw FROM exercise_map WHERE exercise_canonical IN ({cph})", canon)
    ]
    excluded = [n for n in names if n not in set(family)]
    return canon, sorted(set(family)), sorted(excluded)


def get_progression(
    conn: sqlite3.Connection, exercise: str,
    start_date: Optional[str] = None, end_date: Optional[str] = None,
) -> dict:
    names = _match_names(conn, exercise)
    query = {"exercise": exercise, "start_date": start_date, "end_date": end_date}
    if not names:
        return {
            "query": query, "matched_exercise_names": [], "match_note": _match_note(names, exercise),
            "canonical_lift": None, "analysis_names": [], "excluded_variants": [],
            "e1rm_formula": "epley: weight_kg*(1+reps/30)", "series": [], "series_point_count": 0,
            "stall_analysis": progression.stall_analysis([]),
            "flags": [f"no logged sets match '{exercise}'"],
        }

    canon, analysis_names, excluded = _canonical_resolve(conn, names)
    rows = _performed_top_rows(conn, analysis_names, start_date, end_date)
    series = progression.top_set_series(rows)
    week_pts = sum(1 for r in rows if r.get("date_precision") == "week")

    # Staleness: the stall verdict is computed as-of the last logged point for this
    # lift. If that's long before the athlete's most recent training day, the verdict
    # reflects a past era, not current form — make that loud rather than let the agent
    # read an old is_stalled as "now".
    recency = None
    if series:
        last_pt = series[-1]["date"]
        latest_day = conn.execute("SELECT MAX(date) d FROM session WHERE date IS NOT NULL").fetchone()["d"]
        days_stale = None
        if latest_day:
            from datetime import date as _date
            days_stale = (_date.fromisoformat(latest_day[:10]) - _date.fromisoformat(last_pt[:10])).days
        recency = {
            "last_point_date": last_pt,
            "latest_training_day": latest_day,
            "days_since_last_point": days_stale,
            "is_stale": bool(days_stale is not None and days_stale > 90),
        }

    flags = []
    if canon:
        flags.append(
            f"trended on canonical family {canon}; excluded {len(excluded)} substring-matched "
            f"variant(s) (machine/DB/accessory or load-inconsistent): {excluded[:6]}"
            + (" ..." if len(excluded) > 6 else "")
        )
    else:
        flags.append(
            "no exercise_map entry — trend is over raw substring matches, which may mix "
            "incomparable variants; treat with caution"
        )
    if week_pts:
        flags.append(f"{week_pts} contributing set(s) are week-precision; early trend approximate")
    if recency and recency["is_stale"]:
        flags.append(
            f"STALE: last logged {exercise} was {recency['last_point_date']} "
            f"({recency['days_since_last_point']} days before the most recent training day) — "
            f"the stall verdict reflects that period, NOT current form"
        )

    return {
        "query": query, "matched_exercise_names": names, "match_note": _match_note(names, exercise),
        "canonical_lift": canon[0] if len(canon) == 1 else (canon or None),
        "analysis_names": analysis_names, "excluded_variants": excluded,
        "e1rm_formula": "epley: weight_kg*(1+reps/30)",
        "series": series, "series_point_count": len(series),
        "data_recency": recency,
        "stall_analysis": progression.stall_analysis(series),
        "flags": flags,
    }


# ── Tool 3: get_training_load ────────────────────────────────────────────────
def _iso_week_key(d: date):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}", (d - timedelta(days=d.isoweekday() - 1)).isoformat()


def get_training_load(conn: sqlite3.Connection, start_date: str, end_date: str) -> dict:
    weeks: dict = defaultdict(lambda: {
        "strength": {"sessions": set(), "total_sets": 0, "total_reps": 0.0, "tonnage_kg": 0.0},
        "running": {"runs": set(), "distance_m": 0.0},
        "_bw": [], "_sleep": [], "_rhr": [], "_hrv": [], "week_start": None,
    })

    for r in conn.execute(
        """
        SELECT s.date, s.id AS sid, st.reps, st.weight_kg
        FROM strength_set st JOIN session s ON s.id = st.session_id
        WHERE st.is_planned = 0 AND s.date IS NOT NULL AND s.date BETWEEN ? AND ?
        """, (start_date, end_date),
    ):
        d = date.fromisoformat(r["date"][:10])
        key, wstart = _iso_week_key(d)
        wk = weeks[key]; wk["week_start"] = wstart
        st = wk["strength"]
        st["sessions"].add(r["sid"]); st["total_sets"] += 1
        if r["reps"] is not None:
            st["total_reps"] += r["reps"]
            if r["weight_kg"] is not None:
                st["tonnage_kg"] += r["reps"] * r["weight_kg"]

    for r in conn.execute(
        """
        SELECT s.date, s.id AS sid, c.distance_m
        FROM session s JOIN cardio_detail c ON c.session_id = s.id
        WHERE s.activity_type = 'run' AND s.date IS NOT NULL AND s.date BETWEEN ? AND ?
        """, (start_date, end_date),
    ):
        d = date.fromisoformat(r["date"][:10])
        key, wstart = _iso_week_key(d)
        wk = weeks[key]; wk["week_start"] = wstart
        wk["running"]["runs"].add(r["sid"])
        if r["distance_m"]:
            wk["running"]["distance_m"] += r["distance_m"]

    for r in conn.execute(
        "SELECT date, bodyweight_kg FROM v_bodyweight WHERE date BETWEEN ? AND ?",
        (start_date, end_date),
    ):
        d = date.fromisoformat(r["date"][:10])
        key, wstart = _iso_week_key(d)
        wk = weeks[key]; wk["week_start"] = wstart
        if r["bodyweight_kg"] is not None:
            wk["_bw"].append(r["bodyweight_kg"])

    def avg(xs):
        return round(sum(xs) / len(xs), 2) if xs else None

    out = []
    for key in sorted(weeks):
        wk = weeks[key]
        out.append({
            "week": key, "week_start": wk["week_start"],
            "strength": {
                "sessions": len(wk["strength"]["sessions"]),
                "total_sets": wk["strength"]["total_sets"],
                "total_reps": int(wk["strength"]["total_reps"]),
                "tonnage_kg": round(wk["strength"]["tonnage_kg"], 1),
            },
            "running": {
                "runs": len(wk["running"]["runs"]),
                "distance_km": round(wk["running"]["distance_m"] / 1000.0, 1),
            },
            "bodyweight_kg_avg": avg(wk["_bw"]),
            "recovery": {"sleep_score_avg": None, "resting_hr_avg": None, "hrv_ms_avg": None},
        })

    return {
        "query": {"start_date": start_date, "end_date": end_date},
        "weeks": out,
        "recovery_availability": (
            "unavailable — Garmin wellness (sleep, resting HR, HRV) not yet ingested; "
            "only bodyweight (MyFitnessPal) is present"
        ),
        "flags": ["recovery metrics are null pending Garmin ingestion — do not adjust loads for recovery"],
    }


# ── Tool 4: get_recent_blocks ────────────────────────────────────────────────
def get_recent_blocks(conn: sqlite3.Connection, limit: int = 5) -> dict:
    block_rows = conn.execute(
        """
        SELECT b.id AS block_id, b.name AS block_name, b.focus,
               p.name AS program, s.source_layout,
               MIN(s.date) AS date_start, MAX(s.date) AS date_end,
               COUNT(DISTINCT s.id) AS session_count,
               MAX(CASE WHEN s.date_precision='week' THEN 1 ELSE 0 END) AS has_week
        FROM block b
        JOIN session s ON s.block_id = b.id
        LEFT JOIN program p ON p.id = b.program_id
        WHERE s.date IS NOT NULL
        GROUP BY b.id
        ORDER BY date_end DESC
        LIMIT ?
        """, (limit,),
    ).fetchall()

    blocks = []
    for b in block_rows:
        bid = b["block_id"]
        types = {
            r["activity_type"]: r["n"] for r in conn.execute(
                "SELECT activity_type, COUNT(*) n FROM session "
                "WHERE block_id=? GROUP BY activity_type", (bid,))
        }
        top_ex = [
            {"exercise_raw": r["exercise_raw"], "sets": r["n"]} for r in conn.execute(
                """
                SELECT st.exercise_raw, COUNT(*) n
                FROM strength_set st JOIN session s ON s.id = st.session_id
                WHERE s.block_id = ? AND st.is_planned = 0
                GROUP BY st.exercise_raw ORDER BY n DESC LIMIT 6
                """, (bid,))
        ]
        rpe = conn.execute(
            "SELECT AVG(st.rpe) a FROM strength_set st JOIN session s ON s.id=st.session_id "
            "WHERE s.block_id=? AND st.is_planned=0 AND st.rpe IS NOT NULL", (bid,)
        ).fetchone()["a"]
        blocks.append({
            "block_id": bid, "program": b["program"], "block_name": b["block_name"],
            "focus": b["focus"], "source_layout": b["source_layout"],
            "date_start": b["date_start"], "date_end": b["date_end"],
            "date_note": (
                "derived from session dates; approximate where sessions are week-precision"
                if b["has_week"] else "derived from session dates"
            ),
            "session_count": b["session_count"], "activity_types": types,
            "top_exercises": top_ex, "avg_rpe": round(rpe, 1) if rpe is not None else None,
        })

    return {"query": {"limit": limit}, "blocks": blocks, "block_count": len(blocks), "flags": []}
