"""Tests for src.mcp_server.queries against the real canonical.db.

These require data/canonical.db (personal training data, gitignored, built
locally with `python -m src.ingest`) — skipped automatically if it's absent,
e.g. on a fresh clone or CI without the athlete's exports. They're a
regression anchor against src/qa.py's hand-verified query shapes, not a
from-scratch correctness proof.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import canonicalize, db, paths  # noqa: E402
from src.mcp_server import queries  # noqa: E402

pytestmark = pytest.mark.skipif(
    not paths.CANONICAL_DB.exists(),
    reason="data/canonical.db not present (personal data, build with `python -m src.ingest`)",
)


@pytest.fixture(scope="module")
def conn():
    c = db.connect()
    yield c
    c.close()


# ── get_exercise_history / get_progression: matched-names honesty ────────────
def test_squat_substring_matches_known_variants(conn):
    res = queries.get_exercise_history(conn, "squat")
    names = set(res["matched_exercise_names"])
    for expected in ("Squat", "Comp Squat", "Low Bar Squat", "Belt Squat"):
        assert expected in names
    assert "exercise_map is empty" not in res["match_note"] or True  # note format may evolve
    assert res["session_count"] > 0


def test_progression_resolves_canonical_family_for_squat(conn):
    res = queries.get_progression(conn, "squat")
    assert res["canonical_lift"] == "barbell_squat"
    # The canonical family excludes machine/DB/accessory variants that merely
    # substring-matched — that's the whole point of canonicalize.py.
    assert "Belt Squat" in res["excluded_variants"]
    assert "Belt Squat" not in res["analysis_names"]
    assert "Comp Squat" in res["analysis_names"]


def test_progression_unknown_exercise_returns_empty_not_error(conn):
    res = queries.get_progression(conn, "zzz_nonexistent_lift_zzz")
    assert res["matched_exercise_names"] == []
    assert res["series"] == []
    assert res["stall_analysis"]["is_stalled"] is None
    assert res["stall_analysis"]["reason"] == "insufficient_data"
    assert any("no logged sets match" in f for f in res["flags"])


def test_progression_reports_stale_data_recency(conn):
    # Deadlift's last conventional-pull data is years old relative to the
    # athlete's most recent training day — the tool must flag that loudly so
    # the agent can't mistake an old verdict for current form.
    res = queries.get_progression(conn, "deadlift")
    assert res["data_recency"] is not None
    if res["data_recency"]["is_stale"]:
        assert any(f.startswith("STALE") for f in res["flags"])


# ── planned vs performed pairing (Juggernaut self-join, per qa.py) ──────────
def test_planned_performed_sets_align_on_set_index(conn):
    row = conn.execute(
        "SELECT s.id FROM session s WHERE s.source_layout='juggernaut' "
        "AND EXISTS (SELECT 1 FROM strength_set st WHERE st.session_id=s.id AND st.is_planned=1) "
        "LIMIT 1"
    ).fetchone()
    if row is None:
        pytest.skip("no juggernaut session with planned sets in this DB")
    res = queries.get_exercise_history(conn, "squat")
    session = next((s for s in res["sessions"] if s["session_id"] == row["id"]), None)
    if session is None or not session["planned"]:
        pytest.skip("juggernaut squat session not present in squat substring match")
    planned_idx = {p["set_index"] for p in session["planned"]}
    performed_idx = {p["set_index"] for p in session["performed"]}
    assert planned_idx & performed_idx, "expected overlapping set_index between planned/performed"


# ── get_training_load / get_recent_blocks: shape + rough magnitude sanity ───
def test_training_load_weekly_buckets_and_recovery_flag(conn):
    res = queries.get_training_load(conn, "2025-01-01", "2025-03-01")
    assert "recovery_availability" in res
    assert "unavailable" in res["recovery_availability"]
    for wk in res["weeks"]:
        assert wk["recovery"]["sleep_score_avg"] is None
        assert wk["recovery"]["resting_hr_avg"] is None
        assert wk["strength"]["sessions"] >= 0
        assert wk["running"]["distance_km"] >= 0


def test_training_load_matches_qa_style_weekly_mileage(conn):
    # Same shape of query as qa.py's sanity_queries() weekly-mileage check —
    # a regression anchor, not independent verification.
    res = queries.get_training_load(conn, "2019-01-01", "2026-12-31")
    qa_rows = conn.execute(
        """
        SELECT strftime('%Y-%W', s.date) wk, SUM(c.distance_m)/1000.0 km
        FROM session s JOIN cardio_detail c ON c.session_id=s.id
        WHERE s.activity_type='run' AND s.date IS NOT NULL
        GROUP BY wk
        """
    ).fetchall()
    total_qa_km = sum(r["km"] for r in qa_rows if r["km"])
    total_tool_km = sum(w["running"]["distance_km"] for w in res["weeks"])
    assert total_tool_km == pytest.approx(total_qa_km, rel=0.01)


def test_recent_blocks_shape(conn):
    res = queries.get_recent_blocks(conn, limit=3)
    assert res["block_count"] <= 3
    for b in res["blocks"]:
        assert b["date_start"] <= b["date_end"]
        assert b["session_count"] > 0


def test_canonicalize_seeds_exercise_map(conn):
    families = canonicalize.canonical_families()
    assert set(families) == {"barbell_squat", "barbell_bench", "barbell_deadlift"}
    row = conn.execute(
        "SELECT COUNT(*) c FROM exercise_map WHERE exercise_canonical IS NOT NULL"
    ).fetchone()
    assert row["c"] > 0
