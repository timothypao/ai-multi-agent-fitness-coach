"""Layout 1 — Lift Vault "Candito" template (4 files, 2020-2021).

Each file has an ``Inputs`` sheet (1RM-driven prescription, skipped) and per-week
sheets holding PERFORMED per-set actuals:

    <date>                                   <- a training day (real date cell)
              Set 1        Set 2   Set 3     <- header
    Squat  | Warm Up | 100 | x6 | 100 | x6 | 100 | x6 (4) | 95  | x6
    …
    Incline Close | 40(x2) | 3x8             <- accessory: weight + NxM scheme

Main lifts store weight/reps pairs across columns 2/3, 4/5, 6/7, 8/9. Accessory
rows put the weight in col 1 and an 'NxM' scheme in col 2. Dates are real, so
date_precision='exact'. These are logged sets -> is_planned=0.
"""
from __future__ import annotations

import datetime as dt
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from .. import units
from ..records import BlockRec, NoteRec, ProgramRec, SessionRec, StrengthSetRec
from . import base, reference_sheets, xlsx

SOURCE = "sheets"
LAYOUT = "candito"


def _program(path) -> ProgramRec:
    start, end = units.filename_date_range(Path(path).name)
    return ProgramRec(
        name=Path(path).stem,
        source_file=Path(path).name,
        program_type="strength",
        coach="Lift Vault (Candito)",
        start_date=start,
        end_date=end,
    )


def _as_date(v) -> Optional[str]:
    """A day-marker cell -> ISO date, whether it's a datetime or an Excel serial."""
    if isinstance(v, (dt.datetime, dt.date)):
        return v.date().isoformat() if isinstance(v, dt.datetime) else v.isoformat()
    if isinstance(v, (int, float)):
        return units.excel_serial_to_date(v)
    return None


def _per_set_row(grid, r: int, name: str) -> List[StrengthSetRec]:
    """Main-lift row: read (weight, reps) pairs from columns 2/3, 4/5, 6/7, 8/9."""
    sets: List[StrengthSetRec] = []
    for i in range(4):
        wt_cell = xlsx.cell_str(grid, r, 2 + 2 * i)
        reps_cell = xlsx.cell_str(grid, r, 3 + 2 * i)
        if wt_cell is None and reps_cell is None:
            continue
        wt = base.parse_weight_token(wt_cell) if wt_cell else base.WeightToken(None, "unknown")
        reps, note = (None, None)
        if reps_cell:
            reps, note = base.parse_reps_token(reps_cell)
        unit = wt.unit if wt.unit in ("lb", "kg", "bw", "plates") else "lb"
        sets.append(
            StrengthSetRec(
                set_index=i + 1,
                exercise_raw=name,
                reps=reps,
                weight_orig=wt.value,
                unit_orig=unit,
                weight_kg=units.to_kg(wt.value, unit),
                is_planned=False,
                is_inferred_set=False,
                raw_value=" ".join(x for x in (wt_cell, reps_cell) if x),
                notes="; ".join(x for x in (wt.note, note) if x) or None,
            )
        )
    return sets


def _accessory_row(name: str, weight_c: Optional[str], scheme_c: str) -> List[StrengthSetRec]:
    wt = base.parse_weight_token(weight_c) if weight_c else base.WeightToken(None, "lb")
    unit = wt.unit if wt.unit in ("lb", "kg", "bw", "plates") else "lb"
    scheme = base.parse_set_scheme(scheme_c)
    return base.expand_scheme(
        exercise_raw=name,
        scheme=scheme,
        weight=wt.value,
        unit=unit,
        is_planned=False,
        raw_value=" ".join(x for x in (weight_c, scheme_c) if x),
        notes=wt.note,
    )


def _week_num(sheet: str) -> int:
    m = re.search(r"\d+", sheet)
    return int(m.group()) if m else 1


def _subB_date(program: ProgramRec, week: int, day: int) -> Optional[str]:
    if not program.start_date:
        return None
    try:
        d = datetime.fromisoformat(program.start_date)
    except ValueError:
        return None
    return (d + timedelta(weeks=week - 1, days=day - 1)).date().isoformat()


def _parse_subB(grid, sheet, program, block) -> List[SessionRec]:
    """Int_Adv Bench variant: 'Day N' markers, columns Lift|Wt.|Sets|Reps, no
    date cells (week/day anchored -> date_precision='week')."""
    week = _week_num(sheet)
    day = 0
    sessions: List[SessionRec] = []
    current: Optional[SessionRec] = None
    DAY_RE = re.compile(r"^\s*day\s*0*(\d+)", re.I)

    for r in range(0, xlsx.max_row(grid) + 1):
        c0 = xlsx.cell_str(grid, r, 0)
        if c0 and DAY_RE.match(c0):
            day = int(DAY_RE.match(c0).group(1))
            current = SessionRec(
                date=_subB_date(program, week, day),
                date_precision="week",
                activity_type="weight_training",
                source=SOURCE,
                source_id=f"{program.name}|{sheet}|D{day}",
                source_file=program.source_file,
                source_layout=LAYOUT,
                program=program,
                block=block,
            )
            sessions.append(current)
            continue

        name = xlsx.cell_str(grid, r, 1)  # exercise is in col 1 here
        if not name or current is None or name.lower() in ("lift", "exercise"):
            continue
        weight_c = xlsx.cell_str(grid, r, 2)
        sets_c = xlsx.cell_str(grid, r, 3)
        reps_c = xlsx.cell_str(grid, r, 4)
        notes_c = xlsx.cell_str(grid, r, 5)

        set_count = None
        if sets_c:
            try:
                set_count = int(float(sets_c))
            except ValueError:
                set_count = None
        rpe = base.parse_rpe(weight_c)              # 'RPE9 (135)' -> 9
        wt = base.parse_weight_token(weight_c) if weight_c else base.WeightToken(None, "lb")
        unit = wt.unit if wt.unit in ("lb", "kg", "bw", "plates") else "lb"
        weight_list = [wt.value] if wt.value is not None else []
        # A single concatenated weight cell (no comma list) covering multiple
        # sets — same recovery as Idriss/standard_block (e.g. '120100100' for
        # 3 sets -> [120, 100, 100]).
        if weight_c and len(weight_list) <= 1 and set_count and set_count > 1:
            split = base.split_concatenated_weight(weight_c, set_count)
            if split:
                weight_list = split
        current.strength_sets.extend(
            base.build_sets_from_lists(
                exercise_raw=name,
                reps_list=base.parse_number_list(reps_c) if reps_c else [],
                weight_list=weight_list,
                unit=unit,
                is_planned=False,
                rpe=rpe,
                set_count=set_count,
                raw_value=" | ".join(x for x in (weight_c, sets_c, reps_c) if x),
                notes=notes_c,
            )
        )
    return [s for s in sessions if s.strength_sets]


def parse(path) -> List[SessionRec]:
    program = _program(path)
    sessions: List[SessionRec] = []

    for block_index, sheet in enumerate(xlsx.sheet_names(path)):
        # Candito anchors by raw Excel dates, not Day/Week labels, so the
        # shared content-based fallback (reference_sheets.should_skip_sheet)
        # would false-positive here — only the name-based guard applies.
        if reference_sheets.is_known_reference_sheet(sheet):
            continue  # 'Inputs': prescription/1RM sheet — actuals live in the week sheets
        grid = xlsx.load_grid(path, sheet)
        if not grid:
            continue
        block = BlockRec(name=sheet, block_index=block_index)

        # Two sub-layouts: date-row + per-set columns (Int 1/4) vs. 'Lift|Wt|Sets|
        # Reps' with Day markers (Int_Adv Bench 2/3). Detect by the 'Lift' header.
        is_subB = any(
            (xlsx.cell_str(grid, r, 1) or "").lower() == "lift"
            for r in range(0, min(6, xlsx.max_row(grid) + 1))
        )
        if is_subB:
            sessions.extend(_parse_subB(grid, sheet, program, block))
            continue

        current: Optional[SessionRec] = None
        for r in range(0, xlsx.max_row(grid) + 1):
            c0 = xlsx.cell(grid, r, 0)
            date_iso = _as_date(c0)
            if date_iso is not None:
                current = SessionRec(
                    date=date_iso,
                    date_precision="exact",
                    activity_type="weight_training",
                    source=SOURCE,
                    source_id=f"{program.name}|{sheet}|{date_iso}",
                    source_file=program.source_file,
                    source_layout=LAYOUT,
                    program=program,
                    block=block,
                )
                sessions.append(current)
                continue

            name = xlsx.cell_str(grid, r, 0)
            if not name or current is None:
                continue
            low = name.lower()
            if low.startswith("week") or low.startswith("set") or low == "exercise":
                continue

            # Per-set row if any reps token ('x6') is present in the odd columns.
            has_per_set = any(xlsx.cell_str(grid, r, 3 + 2 * i) for i in range(4))
            if has_per_set:
                current.strength_sets.extend(_per_set_row(grid, r, name))
            else:
                scheme_c = xlsx.cell_str(grid, r, 2)
                if scheme_c and "x" in scheme_c.lower():
                    weight_c = xlsx.cell_str(grid, r, 1)
                    current.strength_sets.extend(_accessory_row(name, weight_c, scheme_c))

    # Drop empty day shells.
    return [s for s in sessions if s.strength_sets]
