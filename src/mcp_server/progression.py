"""Deterministic strength-progression math — e1RM and the stall flag.

The whole point of computing this here (not in the model) is that whether a lift
is *stalled* must be a reproducible number, not something the agent eyeballs. The
agent decides what to DO about a stall; this module decides IF one exists.

Design was validated against the athlete's real lifts (`validate_stall.py`), which
killed three naive-version failure modes:
  * a fabricated all-time "peak" (a 12-rep Smith-machine set inflated by Epley) —
    fixed by capping top-set reps at 5, where Epley is reliable;
  * plate-loaded machine sets mis-parsed to <5 kg — fixed by a plausibility floor;
  * "stalled vs your 2022 peak, forever" — fixed by comparing the recent window to
    the *immediately preceding* window, not the global maximum.

Pure functions, stdlib only, no DB/model imports.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import List, Optional, Sequence

# ── Tunable constants (validated against real lifts, not guessed) ──────────────
WINDOW_DAYS = 56             # length of both the recent and the prior baseline window
ABS_THRESHOLD_KG = 2.5       # e1RM gain (recent vs prior) that clears "not stalled"
REL_THRESHOLD_PCT = 1.0      # …or this relative gain, whichever is larger
MIN_RECENT_SESSIONS = 3      # fewer recent-window sessions => is_stalled=None
MIN_PRIOR_SESSIONS = 2       # no prior baseline => is_stalled=None (can't call a stall)
# Epley is only reliable for low-rep top sets; a 12-rep set inflates the estimate,
# so the "top set" is chosen among sets at/below this rep count.
REP_CAP_FOR_TOP_SET = 5
# Real barbell competition-lift top sets are never this light; anything below is a
# unit/parse corruption (e.g. plate-loading read as pounds -> 0.45 kg).
MIN_PLAUSIBLE_TOP_KG = 20.0


def epley_e1rm(weight_kg: float, reps: float) -> float:
    """Epley one-rep-max estimate: weight * (1 + reps/30). reps>=1 assumed."""
    return weight_kg * (1.0 + reps / 30.0)


def _to_date(value) -> Optional[date]:
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def top_set_series(rows: Sequence[dict]) -> List[dict]:
    """One top set per session, time-ordered.

    `rows` are performed sets: dicts with date, session_id, weight_kg, reps, rpe.
    The top set for a session is the max-Epley-e1RM set among sets with reps in
    [1, REP_CAP_FOR_TOP_SET] and weight >= MIN_PLAUSIBLE_TOP_KG. Sessions with no
    qualifying set are dropped (a session of only high-rep or corrupted sets
    contributes no strength-progression point).
    """
    by_session: dict = {}
    for r in rows:
        d = _to_date(r.get("date"))
        w, reps = r.get("weight_kg"), r.get("reps")
        if d is None or w is None or reps is None:
            continue
        if reps < 1 or reps > REP_CAP_FOR_TOP_SET or w < MIN_PLAUSIBLE_TOP_KG:
            continue
        e1 = epley_e1rm(w, reps)
        sid = r.get("session_id")
        cur = by_session.get(sid)
        if cur is None or e1 > cur["_e1"]:
            by_session[sid] = {
                "date": d, "session_id": sid, "top_weight_kg": w, "reps": reps,
                "rpe": r.get("rpe"), "e1rm_kg": round(e1, 1), "_e1": e1,
            }

    series = sorted(by_session.values(), key=lambda p: (p["date"], p["session_id"] or 0))
    for p in series:
        p.pop("_e1", None)
        p["date"] = p["date"].isoformat()
    return series


def stall_analysis(series: Sequence[dict], as_of: Optional[date] = None) -> dict:
    """Deterministic is_stalled: recent window vs the immediately-preceding window.

    "Stalled" means *not progressing lately* — the best e1RM in the trailing
    WINDOW_DAYS fails to beat the best e1RM in the WINDOW_DAYS before it by
    >= max(ABS_THRESHOLD_KG, REL_THRESHOLD_PCT%). Comparing consecutive windows
    (not the global peak) means a years-old PR or a post-layoff comeback doesn't
    read as a permanent stall. Returns the flag AND the numbers behind it; None
    (with a reason) when either window lacks enough data to judge.
    """
    points = [dict(p, _d=_to_date(p["date"])) for p in series if _to_date(p["date"])]
    if as_of is None and points:
        as_of = max(p["_d"] for p in points)

    base = {
        "is_stalled": None,
        "method": (
            f"best e1RM in trailing {WINDOW_DAYS}d does not beat best e1RM in the "
            f"prior {WINDOW_DAYS}d by >= max({ABS_THRESHOLD_KG}kg, {REL_THRESHOLD_PCT}%)"
        ),
        "window_days": WINDOW_DAYS,
        "recent_window": None,
        "prior_window": None,
        "best_e1rm_recent_kg": None,
        "best_e1rm_prior_kg": None,
        "delta_kg": None,
        "delta_pct": None,
        "threshold_kg": ABS_THRESHOLD_KG,
        "new_all_time_high": None,
        "sessions_in_recent": 0,
        "sessions_in_prior": 0,
        "reason": None,
    }
    if as_of is None or not points:
        base["reason"] = "insufficient_data"
        return base

    recent_start = as_of - timedelta(days=WINDOW_DAYS)
    prior_start = as_of - timedelta(days=2 * WINDOW_DAYS)
    recent = [p for p in points if recent_start < p["_d"] <= as_of]
    prior = [p for p in points if prior_start < p["_d"] <= recent_start]
    base["recent_window"] = [recent_start.isoformat(), as_of.isoformat()]
    base["prior_window"] = [prior_start.isoformat(), recent_start.isoformat()]
    base["sessions_in_recent"] = len(recent)
    base["sessions_in_prior"] = len(prior)

    if len(recent) < MIN_RECENT_SESSIONS:
        base["reason"] = "insufficient_recent_data"
        return base
    if len(prior) < MIN_PRIOR_SESSIONS:
        # No adjacent baseline (new block after a gap) — can't call a stall.
        base["reason"] = "no_prior_baseline"
        return base

    best_recent = max(p["e1rm_kg"] for p in recent)
    best_prior = max(p["e1rm_kg"] for p in prior)
    delta = best_recent - best_prior
    threshold = max(ABS_THRESHOLD_KG, best_prior * REL_THRESHOLD_PCT / 100.0)
    # Guard: you cannot be "stalled" at a fresh all-time high. A modest PR (e.g.
    # +1.7 kg to a new best during early gains) beats the prior window by less than
    # the threshold, but it is still forward progress — not a plateau. Only call a
    # stall when the recent window failed to set a new best over ALL prior history.
    before_recent = [p["e1rm_kg"] for p in points if p["_d"] <= recent_start]
    all_time_before = max(before_recent) if before_recent else None
    new_ath = all_time_before is not None and best_recent > all_time_before
    base.update(
        best_e1rm_recent_kg=round(best_recent, 1),
        best_e1rm_prior_kg=round(best_prior, 1),
        delta_kg=round(delta, 1),
        delta_pct=round(100.0 * delta / best_prior, 2) if best_prior else None,
        threshold_kg=round(threshold, 1),
        new_all_time_high=new_ath,
        is_stalled=False if new_ath else bool(delta < threshold),
    )
    return base
