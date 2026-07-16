"""Seed `exercise_map` for the main barbell lifts — the deferred canonicalisation pass.

Phase 1 left `exercise_map` intentionally empty, noting canonicalisation as "a
separate judgment-heavy pass, not an ingestion-time guess". This is that pass,
scoped to exactly what the coaching agent needs to trend: the competition
squat / bench / deadlift.

Why curated lists and not fuzzy matching: a bare "squat" substring merges the
barbell competition squat (~75-155 kg) with belt squat, hack squat, pendulum
squat, and DB split squats (some mis-parsed to <5 kg because plate-loading was
read as pounds). Trending e1RM across that mix is meaningless. Each canonical
family below is **barbell, full-lift, load-consistent** only — machines, dumbbell
and split variants, board/pin presses, and sumo/snatch-grip/RDL pulls are
deliberately excluded (they belong to their own progressions, not the comp lift's).

Idempotent: INSERT OR REPLACE keyed on exercise_raw. Called at the end of ingest
and runnable standalone (`python -m src.canonicalize`).
"""
from __future__ import annotations

import sqlite3

from . import db

# canonical -> (movement_pattern, equipment, muscle_group, [raw member names])
_FAMILIES = {
    "barbell_squat": ("squat", "barbell", "legs", [
        "Squat", "Squats", "Comp Squat", "Competition Squat",
        "HB Squat", "High Bar Squat", "High Bar Squats", "High Bar/SSB Squat",
        "Low Bar Squat", "LB Squat", "Barbell Squat",
        "Competition Pause Squat 0-1-0", "Paused Squat",
        "Close Stance Squat", "Squat Opener",
    ]),
    "barbell_bench": ("horizontal_press", "barbell", "chest", [
        "Bench", "Bench Press", "Comp Bench", "Comp Bench Press",
        "Competition Bench Press 0-1-0", "Competition Tempo Bench Press 3-1-0",
        "TNG Bench", "Tempo Bench", "MG Bench", "MG Bench Press",
    ]),
    "barbell_deadlift": ("hinge", "barbell", "posterior_chain", [
        "Deadlift", "Comp Deadlift", "Competition Deadlift", "Conventional Deadlift",
        "Pause Deadlift", "Pause Deadlift 0-1-0 (just off the floor)",
        "Pause Deadlift Cluster 0-1-0 (45 sec rest b/w each set) (just off the floor)",
        "Deadlift (Straps)", "Deadlift (Hook 1st set, then straps)",
        "Deadlift (370 x 4 Hook)",
    ]),
}


def seed_main_lifts(conn: sqlite3.Connection) -> int:
    """Populate exercise_map for the big-3 barbell families. Returns rows written."""
    n = 0
    for canonical, (pattern, equip, muscle, members) in _FAMILIES.items():
        for raw in members:
            conn.execute(
                "INSERT OR REPLACE INTO exercise_map "
                "(exercise_raw, exercise_canonical, movement_pattern, equipment, muscle_group) "
                "VALUES (?, ?, ?, ?, ?)",
                (raw, canonical, pattern, equip, muscle),
            )
            n += 1
    conn.commit()
    return n


def canonical_families() -> dict:
    """{canonical_id: [raw member names]} — for tools that resolve a query to a family."""
    return {c: members for c, (_, _, _, members) in _FAMILIES.items()}


def main() -> None:
    conn = db.connect()
    n = seed_main_lifts(conn)
    print(f"exercise_map: seeded {n} raw->canonical rows across {len(_FAMILIES)} families")
    conn.close()


if __name__ == "__main__":
    main()
