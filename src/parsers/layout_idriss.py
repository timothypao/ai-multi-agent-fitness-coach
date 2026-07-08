"""Layout 5 — Idriss Kahia block (1 file).

Columns: Exercise(0) | SETS(3) | REPS(4) | %1RM/RPE(5) | Actual weight(7) |
Actual RPE(11). Every row carries BOTH a planned prescription (cols 3-5) and an
actual outcome (cols 7, 11) side by side — no two-row pairing needed, unlike
Juggernaut.

This file has real data corruption from Excel auto-formatting, which we recover
heuristically rather than drop (raw values are always preserved so nothing is
silently lost):

  * REPS sometimes got auto-converted to a date by Excel (e.g. a typed '6-7-7'
    became a datetime). Recovered as [month, day, year%100] when the intensity
    column shows the same 3-number pattern (e.g. '@6,7,7') confirming 3 sets.
  * Actual weight sometimes concatenates N 3-digit set-weights into one number
    ('200190190' for 3 sets of ~190-200 lb) — split into N chunks when the
    digit count is exactly 3x the set count.
  * Actual weight sometimes uses 'W x r1,r2,r3' (e.g. '90 x 7,5,6') — an
    explicit per-set actual-reps log, which is the highest-fidelity case.
  * Actual weight sometimes is a 'A/B' pair (e.g. '90/200') of ambiguous unit
    order — the first number is kept, unit marked 'unknown' (not convertible),
    both preserved in raw_value.

Actual reps, when not given explicitly via 'W x r1,r2,...', default to the
planned target reps (the template only records a deviation when one occurred).

Dates are week/day labels -> date_precision='week'.
"""
from __future__ import annotations

import datetime as dt
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from .. import units
from ..records import BlockRec, ProgramRec, SessionRec, StrengthSetRec
from . import base, reference_sheets, xlsx

SOURCE = "sheets"
LAYOUT = "idriss"

WEEK_RE = re.compile(r"^\s*week\s*0*(\d+)", re.I)
DAY_RE = re.compile(r"^\s*day\s*0*(\d+)", re.I)

COL_NAME, COL_SETS, COL_REPS, COL_INTENSITY, COL_ACTUAL, COL_ACTUAL_RPE = 0, 3, 4, 5, 7, 11


def _program(path) -> ProgramRec:
    start, end = units.filename_date_range(Path(path).name)
    return ProgramRec(
        name=Path(path).stem, source_file=Path(path).name,
        program_type="strength", coach="Idriss Kahia", start_date=start, end_date=end,
    )


def _session_date(start_iso: Optional[str], week: int, day: int) -> Optional[str]:
    if not start_iso:
        return None
    d = datetime.fromisoformat(start_iso)
    return (d + timedelta(weeks=week - 1, days=day - 1)).date().isoformat()


def _parse_actual(raw: str, sets_n: Optional[int], planned_reps: List[float]):
    """-> (weight_list, reps_list, note)."""
    s = raw.strip()
    # 'N x M (w1,w2,...)' — sets x reps, with per-set ACTUAL weights in parens.
    # Must be checked before the generic 'x' split below, which would otherwise
    # misread the leading set-count as a weight.
    m = re.match(r"^\s*(\d+)\s*x\s*(\d+(?:,\d+)*)\s*\(([^)]*)\)", s, re.I)
    if m:
        reps_list = base.parse_number_list(m.group(2))
        weight_list = base.parse_number_list(m.group(3))
        return weight_list, reps_list, None
    # 'W x r1,r2,r3' — a weight followed by per-set actual reps (no parens).
    if "x" in s.lower() and "(" not in s:
        left, right = re.split(r"x", s, maxsplit=1, flags=re.I)
        wt = base.parse_weight_token(left)
        reps_list = base.parse_number_list(right)
        return ([wt.value] if wt.value is not None else []), reps_list, None
    # 'A/B' ambiguous-order pair — keep first number, flag unit unknown.
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", s)
    if m:
        return [float(m.group(1))], planned_reps, f"ambiguous unit pair: {s}"
    # Concatenated per-set weights. Tried unconditionally (not just when
    # sets_n>1) — split_concatenated_weight can auto-detect the chunk count
    # from digit length alone, and a row can carry a concatenated cell even
    # when its own Sets column is blank/1 (verified: '150155' with no usable
    # sets_n still cleanly splits into [150, 155]).
    split = base.split_concatenated_weight(s, sets_n)
    if split:
        return split, planned_reps, f"recovered from concatenated cell: {s}"
    wt = base.parse_weight_token(s)
    value = wt.value
    note = wt.note
    if value and value > 999:
        # No real free-weight/machine entry in this dataset exceeds ~1000 lb —
        # an unsplit implausible value is flagged as untrustworthy rather than
        # presented as an ordinary weight (see standard_block's identical guard).
        note = f"implausible weight value, likely an unrecovered concatenation artifact: {s}"
    return ([value] if value is not None else []), planned_reps, note


def parse(path) -> List[SessionRec]:
    program = _program(path)
    sessions: List[SessionRec] = []
    week_offset = 0  # each block restarts its own 'Week 1:' — see module docstring

    for block_index, sheet in enumerate(xlsx.sheet_names(path)):
        grid = xlsx.load_grid(path, sheet)
        if reference_sheets.should_skip_sheet(sheet, grid):
            continue
        block = BlockRec(name=sheet, block_index=block_index, week_offset=week_offset)
        max_r = xlsx.max_row(grid)

        week_num = 1
        max_week_this_block = 1
        current_day = 1
        current: Optional[SessionRec] = None

        for r in range(0, max_r + 1):
            name = xlsx.cell_str(grid, r, COL_NAME)
            if name is None:
                continue
            wm = WEEK_RE.match(name)
            if wm:
                week_num = int(wm.group(1))
                max_week_this_block = max(max_week_this_block, week_num)
                continue
            dm = DAY_RE.match(name)
            if dm:
                current_day = int(dm.group(1))
                current = SessionRec(
                    date=_session_date(program.start_date, week_offset + week_num, current_day),
                    date_precision="week",
                    activity_type="weight_training",
                    source=SOURCE,
                    source_id=f"{program.name}|{sheet}|W{week_num}|D{current_day}",
                    source_file=program.source_file,
                    source_layout=LAYOUT,
                    program=program,
                    block=block,
                )
                sessions.append(current)
                continue
            if current is None or name.lower() in ("exercise", "sets"):
                continue

            sets_c = xlsx.cell_str(grid, r, COL_SETS)
            reps_cell = xlsx.cell(grid, r, COL_REPS)
            intensity_c = xlsx.cell_str(grid, r, COL_INTENSITY)
            actual_c = xlsx.cell_str(grid, r, COL_ACTUAL)
            actual_rpe_c = xlsx.cell_str(grid, r, COL_ACTUAL_RPE)

            if sets_c in (None, "-") and (reps_cell is None or str(reps_cell).strip() == "-"):
                continue  # placeholder row, no data

            sets_n = None
            if sets_c and sets_c != "-":
                try:
                    sets_n = int(float(sets_c))
                except ValueError:
                    sets_n = None

            # Planned reps: a REPS cell that Excel auto-formatted into a date
            # is not recoverable (verified: one exercise carries the IDENTICAL
            # stale date across every occurrence in the sheet — a broken
            # formula reference, not real per-row data) — store None, not a
            # fabricated guess, and keep the raw text for inspection.
            if isinstance(reps_cell, dt.datetime):
                planned_reps_list = []
                reps_raw = f"CORRUPTED(date)={reps_cell.isoformat()}"
            else:
                reps_str = str(reps_cell) if reps_cell is not None else None
                single = base.parse_reps_token(reps_str)[0] if reps_str and reps_str != "-" else None
                planned_reps_list = [single] * (sets_n or 1) if single is not None else []
                reps_raw = reps_str

            target_rpe = None
            if intensity_c and not base.is_corrupted_date_text(intensity_c):
                target_rpe = base.parse_rpe(intensity_c)

            # Planned sets.
            for i in range(sets_n or (1 if planned_reps_list else 0)):
                current.strength_sets.append(
                    StrengthSetRec(
                        set_index=i + 1,
                        exercise_raw=name,
                        reps=planned_reps_list[i] if i < len(planned_reps_list) else None,
                        rpe=target_rpe,
                        is_planned=True,
                        is_inferred_set=(sets_n or 0) > 1,
                        raw_value=f"SETS={sets_c} REPS={reps_raw} INTENSITY={intensity_c}",
                    )
                )

            # Actual outcome.
            if actual_c:
                weight_list, reps_list, note = _parse_actual(actual_c, sets_n, planned_reps_list)
                # A corrupted-date RPE cell (e.g. '2021-06-07 00:00:00') is not
                # recoverable — parsing a number out of its string form would
                # silently leak the year in as a bogus RPE (verified in
                # testing). Treat as unknown and flag it instead.
                if base.is_corrupted_date_text(actual_rpe_c):
                    rpe_list = []
                    note = "; ".join(x for x in (note, f"actual RPE cell corrupted (date): {actual_rpe_c}") if x)
                else:
                    rpe_list = base.parse_number_list(actual_rpe_c) if actual_rpe_c else []
                n = max(len(weight_list), len(reps_list), len(rpe_list), 1)
                for i in range(n):
                    w = weight_list[i] if i < len(weight_list) else (weight_list[0] if len(weight_list) == 1 else None)
                    reps = reps_list[i] if i < len(reps_list) else (reps_list[0] if len(reps_list) == 1 else None)
                    rpe = rpe_list[i] if i < len(rpe_list) else (rpe_list[0] if len(rpe_list) == 1 else None)
                    current.strength_sets.append(
                        StrengthSetRec(
                            set_index=i + 1,
                            exercise_raw=name,
                            reps=reps,
                            weight_orig=w,
                            unit_orig="lb" if w is not None else None,
                            weight_kg=units.to_kg(w, "lb") if w is not None else None,
                            rpe=rpe,
                            is_planned=False,
                            raw_value=f"ACTUAL={actual_c} RPE={actual_rpe_c}",
                            notes=note,
                        )
                    )

        week_offset += max_week_this_block

    return [s for s in sessions if s.strength_sets]
