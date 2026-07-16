"""Unit tests for src.mcp_server.progression — e1RM and the stall flag.

Synthetic series only (no DB). The real-data sanity check lives in
validate_stall.py, which is a manual-inspection script, not a pytest suite —
these tests pin down the exact boundary behavior that script can't assert on.
"""
from datetime import date

import pytest

from src.mcp_server import progression as prog


def _pt(d: str, weight: float, reps: int, session_id: int | None = None):
    return {"date": d, "session_id": session_id, "weight_kg": weight, "reps": reps}


def test_epley_formula():
    assert prog.epley_e1rm(100, 1) == pytest.approx(103.33, abs=0.01)
    assert prog.epley_e1rm(100, 5) == pytest.approx(116.67, abs=0.01)
    assert prog.epley_e1rm(100, 0) == 100  # degenerate but shouldn't error


def test_top_set_series_picks_max_e1rm_per_session_within_rep_cap():
    rows = [
        _pt("2025-01-01", 100, 5, session_id=1),
        _pt("2025-01-01", 90, 3, session_id=1),   # lower e1RM, same session
        _pt("2025-01-08", 110, 3, session_id=2),
    ]
    series = prog.top_set_series(rows)
    assert len(series) == 2
    assert series[0]["date"] == "2025-01-01"
    assert series[0]["top_weight_kg"] == 100
    assert series[1]["e1rm_kg"] == pytest.approx(prog.epley_e1rm(110, 3), abs=0.1)


def test_top_set_series_excludes_high_rep_sets():
    # A 12-rep set at moderate weight must not out-rank a real low-rep top set —
    # this is the exact bug (a Smith-machine 12-rep set inflating a fake e1RM
    # "peak") that validate_stall.py caught against real data.
    rows = [
        _pt("2025-01-01", 143, 12, session_id=1),  # would Epley to ~200kg if allowed
        _pt("2025-01-01", 100, 5, session_id=1),
    ]
    series = prog.top_set_series(rows)
    assert len(series) == 1
    assert series[0]["top_weight_kg"] == 100


def test_top_set_series_excludes_implausibly_light_sets():
    # Plate-loaded machines mis-parsed as pounds land near-zero kg; must not
    # contaminate the series.
    rows = [
        _pt("2025-01-01", 0.45, 8, session_id=1),
        _pt("2025-01-08", 90, 5, session_id=2),
    ]
    series = prog.top_set_series(rows)
    assert len(series) == 1
    assert series[0]["date"] == "2025-01-08"


def test_top_set_series_drops_rows_with_missing_fields():
    rows = [
        _pt("2025-01-01", None, 5, session_id=1),
        _pt("2025-01-01", 100, None, session_id=1),
        {"date": None, "session_id": 1, "weight_kg": 100, "reps": 5},
    ]
    assert prog.top_set_series(rows) == []


def test_stall_analysis_insufficient_recent_data():
    series = prog.top_set_series([_pt("2025-01-01", 100, 5, session_id=1)])
    sa = prog.stall_analysis(series, as_of=date(2025, 1, 1))
    assert sa["is_stalled"] is None
    assert sa["reason"] == "insufficient_recent_data"


def test_stall_analysis_no_prior_baseline():
    # Enough recent sessions, but nothing before the prior window — a fresh
    # start (e.g. after a long layoff) shouldn't be called a stall.
    rows = [_pt(f"2025-06-{d:02d}", 100 + d, 5, session_id=d) for d in range(1, 6)]
    series = prog.top_set_series(rows)
    sa = prog.stall_analysis(series, as_of=date(2025, 6, 20))
    assert sa["is_stalled"] is None
    assert sa["reason"] == "no_prior_baseline"


def test_stall_analysis_true_plateau():
    # Prior window: rising 100->140. Recent window: flat at 140 (no real gain).
    prior = [_pt(f"2025-01-{d:02d}", 100 + d * 5, 5, session_id=d) for d in range(1, 9)]
    recent = [_pt(f"2025-03-{d:02d}", 140, 5, session_id=100 + d) for d in (1, 8, 15, 22)]
    series = prog.top_set_series(prior + recent)
    sa = prog.stall_analysis(series, as_of=date(2025, 3, 22))
    assert sa["is_stalled"] is True
    assert sa["sessions_in_recent"] >= prog.MIN_RECENT_SESSIONS


def test_stall_analysis_clear_progression_not_stalled():
    prior = [_pt(f"2025-01-{d:02d}", 100 + d, 5, session_id=d) for d in range(1, 9)]
    recent = [_pt(f"2025-03-{d:02d}", 130 + d * 3, 5, session_id=100 + d) for d in (1, 8, 15)]
    series = prog.top_set_series(prior + recent)
    sa = prog.stall_analysis(series, as_of=date(2025, 3, 15))
    assert sa["is_stalled"] is False


def test_stall_analysis_never_stalled_at_fresh_all_time_high():
    # A modest PR (below the abs/rel threshold vs the immediately-prior window)
    # that is still a new all-time high must never read as "stalled" — this is
    # the false-positive class validate_stall.py's ATH guard eliminated.
    # as_of=2025-03-15 -> recent window (2025-01-18, 2025-03-15], prior window
    # (2024-11-21, 2025-01-18], everything else is "old".
    old = [_pt(f"2024-{m:02d}-01", 80, 5, session_id=m) for m in range(1, 7)]        # e1RM 93.3
    prior = [_pt(f"2024-12-{d:02d}", 85, 5, session_id=200 + d) for d in (1, 15)] + \
            [_pt("2025-01-05", 85, 5, session_id=203)]                              # e1RM 99.2
    recent = [_pt(f"2025-0{m}-{d:02d}", 86, 5, session_id=300 + m * 10 + d)
              for m, d in [(2, 1), (2, 15), (3, 1)]]                                # e1RM 100.3
    series = prog.top_set_series(old + prior + recent)
    sa = prog.stall_analysis(series, as_of=date(2025, 3, 15))
    assert sa["delta_kg"] < sa["threshold_kg"], "test setup: recent gain should be below threshold"
    assert sa["new_all_time_high"] is True
    assert sa["is_stalled"] is False


def test_stall_analysis_empty_series():
    sa = prog.stall_analysis([])
    assert sa["is_stalled"] is None
    assert sa["reason"] == "insufficient_data"
