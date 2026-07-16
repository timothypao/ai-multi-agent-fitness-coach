"""Stdio MCP server exposing the 4 read-only coaching tools over canonical.db.

Run standalone (e.g. for `mcp dev` or a Claude Desktop config):
    python -m src.mcp_server.server

Thin dispatch layer only — all substance lives in queries.py / progression.py,
which stay MCP-free and independently unit-testable. One shared read-only
connection for the process lifetime (the DB is rebuilt offline by src.ingest,
never written to here).
"""
from __future__ import annotations

from typing import Optional

from mcp.server.fastmcp import FastMCP

from .. import db
from . import queries

mcp = FastMCP(
    name="fitness-coach",
    instructions=(
        "Read-only tools over one athlete's canonical training history "
        "(strength, running, bodyweight). Exercise names are raw and "
        "uncanonicalized except for the barbell squat/bench/deadlift, so "
        "always read matched_exercise_names / analysis_names in results."
    ),
)

_conn = None


def _connection():
    global _conn
    if _conn is None:
        _conn = db.connect()
    return _conn


@mcp.tool()
def get_exercise_history(
    exercise: str, start_date: Optional[str] = None, end_date: Optional[str] = None
) -> dict:
    """Per-session performed AND planned sets for an exercise (substring match on
    raw names). Use for detailed prescribed-vs-performed inspection of a lift."""
    return queries.get_exercise_history(_connection(), exercise, start_date, end_date)


@mcp.tool()
def get_progression(
    exercise: str, start_date: Optional[str] = None, end_date: Optional[str] = None
) -> dict:
    """Deterministic top-set/e1RM trend for an exercise, plus a computed
    is_stalled flag (recent-vs-prior 56-day window) with the numbers behind it.
    is_stalled is ground truth — do not second-guess it, reason about what to
    do given it. Check data_recency.is_stale before treating the verdict as
    current."""
    return queries.get_progression(_connection(), exercise, start_date, end_date)


@mcp.tool()
def get_training_load(start_date: str, end_date: str) -> dict:
    """Weekly (ISO week) buckets of strength volume, running mileage, and
    bodyweight over a date range. Recovery metrics (sleep/HRV/resting HR) are
    always null pending Garmin ingestion — see recovery_availability."""
    return queries.get_training_load(_connection(), start_date, end_date)


@mcp.tool()
def get_recent_blocks(limit: int = 5) -> dict:
    """Summaries of the last N training blocks (by most recent session date):
    program, focus, date range, session/activity mix, top exercises, avg RPE."""
    return queries.get_recent_blocks(_connection(), limit)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
