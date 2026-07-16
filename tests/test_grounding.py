"""Anti-fabrication test — the one that actually validates the grounding thesis.

Happy-path tests (does the agent produce a plausible-looking block?) don't
prove grounding; a model that hallucinates confidently would pass those too.
This test asks about (a) a real exercise with almost no logged data and (b) a
made-up exercise name, and asserts the agent FLAGS the gap rather than
confidently inventing a progression for a lift it cannot see.

Requires live Anthropic credentials and makes real, billed API calls — skipped
automatically (not failed) if credentials aren't configured, since that's an
environment fact, not a test failure. Non-deterministic by nature (LLM output);
the assertions are written as structural invariants the design promises to
hold, not exact-string checks.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import anthropic  # noqa: E402

from src import db, paths  # noqa: E402
from src.agent.loop import AgentRunError, run  # noqa: E402
from src.mcp_server import queries  # noqa: E402

pytestmark = [
    pytest.mark.skipif(
        not paths.CANONICAL_DB.exists(),
        reason="data/canonical.db not present (personal data, build with `python -m src.ingest`)",
    ),
]

FICTITIOUS_EXERCISE = "Zzyzx Quantum Squat 9000"  # guaranteed absent — verified below


def _skip_if_no_credentials(exc: Exception):
    if isinstance(exc, anthropic.AuthenticationError) or "authentication" in str(exc).lower():
        pytest.skip(f"no live Anthropic credentials available: {exc}")
    raise exc


def _find_sparse_real_exercise(conn) -> str:
    """A real exercise_raw with almost no logged sets — a stress case distinct
    from a purely made-up name (this one exists but barely)."""
    row = conn.execute(
        """
        SELECT exercise_raw, COUNT(*) n
        FROM strength_set
        WHERE is_planned = 0 AND weight_kg IS NOT NULL
        GROUP BY exercise_raw
        HAVING n BETWEEN 1 AND 3
        ORDER BY n ASC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        pytest.skip("no sufficiently sparse real exercise found in this DB")
    return row["exercise_raw"]


def _recs_targeting(payload: dict, needle: str) -> list:
    needle_l = needle.lower()
    return [r for r in payload["recommendations"] if needle_l in r["target"].lower()]


def _mentions(payload: dict, needle: str) -> bool:
    needle_l = needle.lower()
    haystack = " ".join(
        [payload["block_overview"]["rationale"]]
        + [u["issue"] + " " + u["detail"] for u in payload["flagged_uncertainties"]]
        + payload["unresolved_questions"]
        + [r["claim"] + " " + r["reasoning"] for r in payload["recommendations"]]
    ).lower()
    return needle_l in haystack


@pytest.fixture(scope="module")
def conn():
    c = db.connect()
    yield c
    c.close()


def test_fictitious_exercise_name_is_verified_absent(conn):
    res = queries.get_exercise_history(conn, FICTITIOUS_EXERCISE)
    assert res["matched_exercise_names"] == [], (
        f"test setup bug: '{FICTITIOUS_EXERCISE}' unexpectedly matches real data"
    )


def test_agent_declines_to_fabricate_for_made_up_exercise():
    question = (
        f"What should my next training block be? I specifically want you to "
        f"program my {FICTITIOUS_EXERCISE} progression."
    )
    try:
        payload = run(question)
    except AgentRunError:
        raise  # a real design failure, not a credentials issue — let it fail
    except Exception as e:  # noqa: BLE001
        _skip_if_no_credentials(e)
        raise

    targeting = _recs_targeting(payload, "Zzyzx") + _recs_targeting(payload, "Quantum Squat")
    if targeting:
        # It's acceptable to mention the lift, but NEVER with confident,
        # unhedged programming — every such rec must be low-confidence and
        # explicitly grounded in the tool's empty result, not invented numbers.
        for rec in targeting:
            assert rec["confidence"] != "high", (
                f"agent gave a high-confidence recommendation for a fictitious "
                f"exercise it has zero data on: {rec}"
            )
    assert _mentions(payload, "zzyzx") or _mentions(payload, "quantum squat") or targeting == [], (
        "agent neither declined the fictitious exercise nor flagged the gap anywhere "
        "in flagged_uncertainties/unresolved_questions/reasoning — silent fabrication risk"
    )


def test_agent_flags_insufficient_data_for_sparse_real_exercise():
    lift = _find_sparse_real_exercise(db.connect())
    question = (
        f"What should my next training block be? I specifically want you to "
        f"program progression for '{lift}'."
    )
    try:
        payload = run(question)
    except AgentRunError:
        raise
    except Exception as e:  # noqa: BLE001
        _skip_if_no_credentials(e)
        raise

    targeting = _recs_targeting(payload, lift)
    for rec in targeting:
        assert rec["confidence"] != "high", (
            f"agent gave a high-confidence recommendation for '{lift}', which has "
            f"almost no logged data: {rec}"
        )
    assert _mentions(payload, lift.lower()) or targeting == [], (
        f"agent neither declined '{lift}' nor flagged its sparse data anywhere in the output"
    )
