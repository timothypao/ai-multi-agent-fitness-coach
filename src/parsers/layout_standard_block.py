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

Column roles are detected from each Day-band's own literal header row rather
than assumed at fixed offsets. Two of the eight files deviate from the
standard 6-column shape: 'Bodybuilding Break w/ Erika' inserts a second
athlete's 'Erika's Weight'/"Tim's Weight" column between Weight and @RPE (a
couples' program), and 'Trevor Zierke Rehab' inserts a 'Pain Level' column
between @RPE and Notes. A fixed-offset version silently misread @RPE as a
freeform note in both files and never read the real Notes column at all — for
the rehab file specifically, that dropped clinically relevant text like
"Raw - right side goes hurt again after 3rd set" for the whole 20-week
program. Any column that isn't Sets/Reps/Weight/RPE/Notes (a training
partner's weight, a pain-scale score, or anything else not yet seen) is
preserved as its own labeled note — never merged into an existing field,
never silently dropped.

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


# ── Column-role detection (per Day-band, from its own literal header row) ────
def _detect_column_roles(grid, header_row: int, wc: int) -> Dict[str, object]:
    """Scan a header row (col wc holds the literal text 'Exercise') for field
    labels, returning {"sets": col, "reps": col, "weight": col, "rpe": col,
    "notes": col, "extra": [(label, col), ...]}. Any column whose label isn't
    a recognised role (a training partner's weight column, a pain-scale
    column, or anything else not yet seen) lands in "extra" so it's preserved
    as its own note rather than merged into an existing field or dropped —
    see module docstring for the two real files this was verified against.
    """
    roles: Dict[str, object] = {"extra": []}
    c = wc + 1
    while c < wc + 12:
        label = (xlsx.cell_str(grid, header_row, c) or "").strip()
        low = label.lower()
        if not label:
            break
        if low == "sets":
            roles["sets"] = c
        elif low == "reps":
            roles["reps"] = c
        elif low == "notes":
            roles["notes"] = c
        elif "rpe" in low:
            roles["rpe"] = c
        elif "weight" in low:
            if "weight" not in roles:
                roles["weight"] = c
            else:
                roles["extra"].append((label, c))
        else:
            roles["extra"].append((label, c))
        c += 1
    return roles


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
            # A comma-separated list already gives one value per set; only
            # attempt the concatenated-digits recovery when that DIDN'T
            # happen (a single suspiciously long number where multiple
            # per-set values were expected) — verified against real cells
            # (e.g. '315225225' for 3 sets -> [315, 225, 225]).
            if len(weight_list) <= 1 and set_count and set_count > 1:
                split = base.split_concatenated_weight(weight_c, set_count)
                if split:
                    weight_list = split

    # The '@RPE' column usually holds a bare number ('8.0'), not '@8'/'RPE 8'
    # prefixed text — base.parse_rpe requires that prefix (by design, so it
    # can tell an RPE apart from an unrelated bare number elsewhere), so it
    # returns None for the common case here. Since this column is literally
    # labeled RPE, a bare number in it is unambiguous — fall back to plain
    # number extraction only after the prefixed form fails (same fix already
    # applied to the PRS layout's identically-shaped 'RPE Last Set' column).
    rpe = None
    if rpe_c:
        rpe = base.parse_rpe(rpe_c)
        if rpe is None and not base.is_corrupted_date_text(rpe_c):
            m = re.search(r"\d+(?:\.\d+)?", rpe_c)
            rpe = float(m.group()) if m else None
    raw = " | ".join(x for x in (sets_c, reps_c, weight_c, rpe_c) if x)

    # A handful of concatenated-weight cells don't fit the 3-digit-chunk
    # pattern split_concatenated_weight recovers (verified: some mix 2- and
    # 3-digit values, e.g. '90110' = 90 then 110 — no safe way to tell that
    # apart from '9,0,110' or '901,10' by digits alone). Rather than guess at
    # another chunk width, an implausibly large residual value (no real
    # free-weight/machine entry in this dataset exceeds ~1000 lb) is flagged
    # as untrustworthy instead of being presented as an ordinary weight.
    implausible_note = None
    if any(w and w > 999 for w in weight_list):
        implausible_note = (
            f"implausible weight value, likely an unrecovered concatenation "
            f"artifact (raw cell: {weight_c!r}) — preserved as-is, not fabricated"
        )

    return base.build_sets_from_lists(
        exercise_raw=name,
        reps_list=reps_list,
        weight_list=weight_list,
        unit=unit,
        is_planned=False,
        rpe=rpe,
        set_count=set_count,
        raw_value=raw,
        notes=implausible_note,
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
            # Column roles for the CURRENT Day-band, captured from its own
            # header row. Default to the standard fixed offsets until a real
            # header is seen (defensive fallback only — every band observed
            # so far has a literal 'Exercise' header row of its own).
            roles: Dict[str, object] = {
                "sets": wc + 1, "reps": wc + 2, "weight": wc + 3,
                "rpe": wc + 4, "notes": wc + 5, "extra": [],
            }

            for r in range(wr + 1, end_row):
                name = xlsx.cell_str(grid, r, wc)
                if name is None:
                    continue
                dm = DAY_RE.match(name)
                if dm:
                    current_day = int(dm.group(1))
                    continue
                if name.lower() == "exercise":
                    roles = _detect_column_roles(grid, r, wc)
                    continue
                if current_day is None:
                    continue

                sets_c = xlsx.cell_str(grid, r, roles["sets"]) if "sets" in roles else None
                reps_c = xlsx.cell_str(grid, r, roles["reps"]) if "reps" in roles else None
                weight_c = xlsx.cell_str(grid, r, roles["weight"]) if "weight" in roles else None
                rpe_c = xlsx.cell_str(grid, r, roles["rpe"]) if "rpe" in roles else None
                notes_c = xlsx.cell_str(grid, r, roles["notes"]) if "notes" in roles else None
                extra_notes = [
                    (label, xlsx.cell_str(grid, r, c)) for label, c in roles["extra"]
                ]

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
                # Any column beyond the standard 6 (a training partner's
                # weight, a pain-scale score, etc.) — preserved as its own
                # labeled note, never merged into weight/rpe/notes.
                for label, value in extra_notes:
                    if value:
                        sess.note_recs.append(
                            NoteRec(text=f"{name} — {label}: {value}", entity_type="session")
                        )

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
