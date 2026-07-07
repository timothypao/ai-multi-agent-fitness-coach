"""Layout 7 — the dominant modern template (8 files, 2022-2026).

Grid shape (verified against Revival / Marathon / Bearathon):

  * Each sheet is a training block; weeks are tiled HORIZONTALLY. A 'Week N'
    label anchors the top-left of that week's column band. Bands wrap: a 57-week
    file stacks several row-bands of weeks down the sheet.
  * Under a week anchor, day-sections stack vertically:
        Day X - <focus>
        Exercise | Sets | Reps | Weight | @RPE | Notes
        <exercise rows…>
        <blank>
  * Reps/weights are per-set lists ('15,15,12,10' / '40,40,50,50'), dumbbells as
    "35's", bodyweight as 'BW'. Running appears as an inline row (name contains
    'run'/'5K', with a MM:SS time in an adjacent cell).

Dates are week/day labels only -> anchored to the program start (from the
filename) + week/day offset, at date_precision='week'. These sheets record what
was performed, so sets are is_planned=0.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .. import units
from ..records import (
    BlockRec,
    CardioDetailRec,
    NoteRec,
    ProgramRec,
    SessionRec,
    StrengthSetRec,
)
from . import base, reference_sheets, xlsx

SOURCE = "sheets"
LAYOUT = "standard_block"

WEEK_RE = re.compile(r"^\s*week\s*0*(\d+)", re.I)
DAY_RE = re.compile(r"^\s*day\s*0*(\d+)", re.I)
RUN_RE = re.compile(r"\b(run|jog|marathon|tempo|mile|\d+\s*k\b|5k|10k|half)\b", re.I)
DURATION_RE = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b")
DIST_MI_RE = re.compile(r"(\d+(?:\.\d+)?)\s*mi", re.I)
DIST_KM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*k(?:m)?\b", re.I)


# ── Program-level metadata ────────────────────────────────────────────────────
def _program_type(stem: str) -> str:
    s = stem.lower()
    if "marathon" in s or "half" in s or "bearathon" in s:
        return "running"
    if "hybrid" in s:
        return "hybrid"
    if "rehab" in s:
        return "rehab"
    if "bodybuilding" in s:
        return "bodybuilding"
    return "strength"


def _program(path) -> ProgramRec:
    stem = Path(path).stem
    start, end = units.filename_date_range(Path(path).name)
    return ProgramRec(
        name=stem,
        source_file=Path(path).name,
        program_type=_program_type(stem),
        start_date=start,
        end_date=end,
    )


def _session_date(start_iso: Optional[str], week: int, day: int) -> Optional[str]:
    if not start_iso:
        return None
    try:
        d = datetime.fromisoformat(start_iso)
    except ValueError:
        return None
    return (d + timedelta(weeks=week - 1, days=day - 1)).date().isoformat()


# ── Running-row extraction ────────────────────────────────────────────────────
def _extract_cardio(name: str, cells: List[str]) -> CardioDetailRec:
    blob = " ".join([name] + [c for c in cells if c])
    distance_m = None
    unit = None
    m = DIST_MI_RE.search(blob)
    if m:
        distance_m, unit = units.mi_to_m(float(m.group(1))), "mi"
    else:
        m = DIST_KM_RE.search(blob)
        if m:
            distance_m, unit = float(m.group(1)) * 1000.0, "km"
    dur = DURATION_RE.search(blob)
    duration_s = units.parse_duration_to_seconds(dur.group(1)) if dur else None
    return CardioDetailRec(
        distance_m=distance_m,
        distance_orig=float(m.group(1)) if m else None,
        unit_orig=unit,
        moving_time_s=duration_s,
        elapsed_time_s=duration_s,
        avg_pace_s_per_km=units.distance_time_to_pace_s_per_km(distance_m, duration_s),
        raw_value=blob[:200],
    )


# ── Strength-row parsing ──────────────────────────────────────────────────────
def _parse_strength_row(
    name: str, sets_c: Optional[str], reps_c: Optional[str],
    weight_c: Optional[str], rpe_c: Optional[str],
) -> List[StrengthSetRec]:
    set_count = None
    if sets_c:
        try:
            set_count = int(float(sets_c))
        except ValueError:
            set_count = None

    reps_list = base.parse_number_list(reps_c) if reps_c else []

    unit = "lb"
    weight_list: List[float] = []
    if weight_c:
        wl = weight_c.strip().lower()
        if wl in ("bw", "bodyweight"):
            unit = "bw"
        else:
            weight_list = base.parse_number_list(weight_c)

    rpe = base.parse_rpe(rpe_c) if rpe_c else None
    raw = " | ".join(x for x in (sets_c, reps_c, weight_c, rpe_c) if x)

    return base.build_sets_from_lists(
        exercise_raw=name,
        reps_list=reps_list,
        weight_list=weight_list,
        unit=unit,
        is_planned=False,
        rpe=rpe,
        set_count=set_count,
        raw_value=raw,
    )


# ── Main parse ────────────────────────────────────────────────────────────────
def parse(path) -> List[SessionRec]:
    program = _program(path)
    sessions: Dict[Tuple[int, int], SessionRec] = {}

    for block_index, sheet in enumerate(xlsx.sheet_names(path)):
        grid = xlsx.load_grid(path, sheet)
        if reference_sheets.should_skip_sheet(sheet, grid):
            continue
        max_r = xlsx.max_row(grid)
        block = BlockRec(name=sheet, block_index=block_index)

        # Collect week anchors: (row, col, week_num).
        anchors: List[Tuple[int, int, int]] = []
        for (r, c), v in grid.items():
            m = WEEK_RE.match(str(v))
            if m:
                anchors.append((r, c, int(m.group(1))))
        if not anchors:
            continue
        band_rows = sorted({r for r, _, _ in anchors})

        for (wr, wc, week_num) in anchors:
            # This week's rows span until the next horizontal band (or sheet end).
            end_row = next((br for br in band_rows if br > wr), max_r + 1)
            current_day: Optional[int] = None

            for r in range(wr + 1, end_row):
                name = xlsx.cell_str(grid, r, wc)
                if name is None:
                    continue
                dm = DAY_RE.match(name)
                if dm:
                    current_day = int(dm.group(1))
                    continue
                if name.lower() == "exercise":
                    continue
                if current_day is None:
                    continue

                sets_c = xlsx.cell_str(grid, r, wc + 1)
                reps_c = xlsx.cell_str(grid, r, wc + 2)
                weight_c = xlsx.cell_str(grid, r, wc + 3)
                rpe_c = xlsx.cell_str(grid, r, wc + 4)
                notes_c = xlsx.cell_str(grid, r, wc + 5)

                key = (week_num, current_day)
                if key not in sessions:
                    sessions[key] = SessionRec(
                        date=_session_date(program.start_date, week_num, current_day),
                        date_precision="week",
                        source=SOURCE,
                        source_id=f"{program.name}|W{week_num}|D{current_day}",
                        source_file=program.source_file,
                        source_layout=LAYOUT,
                        program=program,
                        block=block,
                    )
                sess = sessions[key]

                if RUN_RE.search(name):
                    cardio = _extract_cardio(name, [sets_c, reps_c, weight_c, notes_c])
                    if sess.cardio is None:
                        sess.cardio = cardio
                    sess.note_recs.append(
                        NoteRec(text=f"{name}: {cardio.raw_value}", entity_type="session")
                    )
                else:
                    sess.strength_sets.extend(
                        _parse_strength_row(name, sets_c, reps_c, weight_c, rpe_c)
                    )
                if notes_c:
                    sess.note_recs.append(NoteRec(text=f"{name}: {notes_c}", entity_type="session"))

    # Finalise activity_type per session.
    out: List[SessionRec] = []
    for sess in sessions.values():
        has_str = bool(sess.strength_sets)
        has_cardio = sess.cardio is not None
        if has_str and has_cardio:
            sess.activity_type = "hybrid"
        elif has_str:
            sess.activity_type = "weight_training"
        elif has_cardio:
            sess.activity_type = "run"
        else:
            sess.activity_type = "workout"
        # Drop empty shells (a Day header with no exercises).
        if has_str or has_cardio:
            out.append(sess)
    return out
