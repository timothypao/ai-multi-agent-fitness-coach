"""SQLite access layer: connect, (re)build schema, and load parser records.

Parsers stay SQL-free; this module owns every INSERT. Program/block rows are
de-duplicated within a rebuild so repeated references collapse to one row.
"""
from __future__ import annotations

import sqlite3
from dataclasses import asdict
from typing import Dict, Iterable, List, Optional, Tuple

from . import paths
from .records import (
    BlockRec,
    DailyMetricRec,
    NutritionEntryRec,
    ProgramRec,
    SessionRec,
)


def connect(db_path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path or paths.CANONICAL_DB))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def build_schema(conn: sqlite3.Connection, schema_path=None) -> None:
    """Run schema.sql. It drops every object first, so this is a clean rebuild."""
    sql = (schema_path or paths.SCHEMA_SQL).read_text()
    conn.executescript(sql)
    conn.commit()


def _insert(conn: sqlite3.Connection, table: str, row: Dict) -> int:
    """Insert a dict (skipping None-only bookkeeping is unnecessary — columns
    accept NULL) and return the new rowid."""
    cols = list(row.keys())
    placeholders = ", ".join("?" for _ in cols)
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
    cur = conn.execute(sql, [row[c] for c in cols])
    return cur.lastrowid


# ── Program / block de-duplication caches (per load call) ─────────────────────
class _RefCache:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._programs: Dict[Tuple, int] = {}
        self._blocks: Dict[Tuple, int] = {}

    def program_id(self, prog: Optional[ProgramRec]) -> Optional[int]:
        if prog is None:
            return None
        key = (prog.name, prog.source_file)
        if key not in self._programs:
            self._programs[key] = _insert(self.conn, "program", asdict(prog))
        return self._programs[key]

    def block_id(self, program_id: Optional[int], block: Optional[BlockRec]) -> Optional[int]:
        if block is None:
            return None
        key = (program_id, block.name)
        if key not in self._blocks:
            row = asdict(block)
            row["program_id"] = program_id
            self._blocks[key] = _insert(self.conn, "block", row)
        return self._blocks[key]


def _b(value: bool) -> int:
    return 1 if value else 0


def load_sessions(conn: sqlite3.Connection, sessions: Iterable[SessionRec]) -> int:
    """Insert sessions and all their children. Returns the count inserted."""
    cache = _RefCache(conn)
    count = 0
    for s in sessions:
        program_id = cache.program_id(s.program)
        block_id = cache.block_id(program_id, s.block)

        session_id = _insert(
            conn,
            "session",
            {
                "program_id": program_id,
                "block_id": block_id,
                "date": s.date,
                "date_precision": s.date_precision,
                "activity_type": s.activity_type,
                "name": s.name,
                "source": s.source,
                "source_id": s.source_id,
                "source_file": s.source_file,
                "source_layout": s.source_layout,
                "is_planned": _b(s.is_planned),
                "duration_s": s.duration_s,
                "calories": s.calories,
                "relative_effort": s.relative_effort,
                "avg_hr": s.avg_hr,
                "max_hr": s.max_hr,
                "total_sets": s.total_sets,
                "total_reps": s.total_reps,
                "total_weight_kg": s.total_weight_kg,
                "notes": s.notes,
            },
        )
        count += 1

        for st in s.strength_sets:
            _insert(
                conn,
                "strength_set",
                {
                    "session_id": session_id,
                    "set_index": st.set_index,
                    "exercise_raw": st.exercise_raw,
                    "exercise_canonical": None,
                    "reps": st.reps,
                    "weight_orig": st.weight_orig,
                    "unit_orig": st.unit_orig,
                    "weight_kg": st.weight_kg,
                    "rpe": st.rpe,
                    "is_planned": _b(st.is_planned),
                    "is_inferred_set": _b(st.is_inferred_set),
                    "raw_value": st.raw_value,
                    "notes": st.notes,
                },
            )

        if s.cardio is not None:
            row = asdict(s.cardio)
            row["session_id"] = session_id
            _insert(conn, "cardio_detail", row)

        for n in s.note_recs:
            _insert(
                conn,
                "note",
                {
                    "entity_type": n.entity_type,
                    "entity_id": session_id,
                    "date": n.date or s.date,
                    "author": n.author,
                    "text": n.text,
                    "source_file": n.source_file or s.source_file,
                    "source": n.source or s.source,
                },
            )
    conn.commit()
    return count


def load_daily_metrics(conn: sqlite3.Connection, rows: Iterable[DailyMetricRec]) -> int:
    count = 0
    for r in rows:
        _insert(conn, "daily_metrics", asdict(r))
        count += 1
    conn.commit()
    return count


def load_nutrition(conn: sqlite3.Connection, rows: Iterable[NutritionEntryRec]) -> int:
    count = 0
    for r in rows:
        entry_id = _insert(conn, "nutrition_entry", asdict(r))
        count += 1
        # Fan meal notes out to the shared note table (the semantic-search bridge).
        if r.note:
            _insert(
                conn,
                "note",
                {
                    "entity_type": "nutrition",
                    "entity_id": entry_id,
                    "date": r.date,
                    "author": "self",
                    "text": r.note,
                    "source_file": r.source_file,
                    "source": r.source,
                },
            )
    conn.commit()
    return count
