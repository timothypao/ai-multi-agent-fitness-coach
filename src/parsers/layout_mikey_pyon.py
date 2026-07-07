"""Layout 4 — Mikey Pyon coded grid (2 files: Summer OFS 21, Fall Comp 21).

One sheet per week; sheet name is a week ordinal (may carry a suffix like
'skip 6', '9 Del', '14 Half Del'). Row 0, col 0 holds a REAL date — always that
week's Monday (verified empirically) — making this the highest-date-fidelity
one-off layout: weekday labels below ('Mon', 'Wed', 'Fri', 'Sat', ...) resolve
to exact dates via an offset from that Monday, so date_precision='exact' except
for the 'Rehab' block, which is prescribed to recur rather than on one specific
day.

Columns: Exercise(1) | Volume(2, an 'NxM' scheme) | Intensity(3, a 'T#' tier
code) | Notes(4) | Weight(6) | TR(7, another 'T#'-style code).

The T-codes (Intensity, TR) are a coaching shorthand whose exact meaning
(e.g. a %1RM tier keyed to a chart that isn't in this file) can't be recovered
from the spreadsheet alone. Rather than guess, they are preserved verbatim in
notes/raw_value and NOT decoded into a numeric intensity — a wrong decode here
would silently corrupt the load data, which is worse than leaving it as text.

Weight cells occasionally concatenate per-set weights with no separator (same
corruption as the Idriss file) — recovered via the same
``base.split_concatenated_weight`` heuristic.

Two structural bugs were found and fixed by spot-checking real cells:

  * ONLY a recognised weekday name or 'Rehab' may start a new session. Column
    0 sometimes holds a frequency NOTE rather than a day marker — e.g. row
    25's '4-6x Weekly' (a note on how often to do the Rehab block) — and an
    earlier version treated ANY non-null column-0 cell as a new day, which
    split the Rehab routine's exercises across two spurious sessions every
    single week (13+ occurrences). Anything else non-null in column 0 is now
    attached as a note to the CURRENT session instead of starting a new one.
  * The Fall Comp file's 'Comp' sheet is a 1RM-percentage reference table, not
    training data (same class as Candito's 'Inputs' or Idriss's 'Athlete
    Profile') — it has no skip logic of its own here, so it was previously
    ingested as real sessions, turning training-max WEIGHT VALUES into fake
    EXERCISE NAMES (e.g. exercise_raw='208.33'). Now guarded by the shared
    ``reference_sheets`` module (which also catches the next unnamed
    calculator tab by content, not just this one by name).
  * One sheet ('3' in the Fall Comp file) has a corrupted date-anchor cell
    (a stray '4.0' instead of a real date) — every session in that sheet
    would otherwise get date=None. Recovered by interpolating from the
    nearest neighbouring sheets' own valid anchors (this file is one sheet
    per week, so a 7-day-per-sheet cadence is a safe assumption BETWEEN two
    directly-observed anchors) — but such sessions are downgraded to
    date_precision='week' (never 'exact', since the anchor itself is inferred,
    not read from the sheet) and flagged with a note carrying the raw
    corrupted cell value, honoring "prefer None/approximate + a flag over a
    confident-looking but unverified date."
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional

from .. import units
from ..records import BlockRec, NoteRec, ProgramRec, SessionRec
from . import base, reference_sheets, xlsx

SOURCE = "sheets"
LAYOUT = "mikey_pyon"

_WEEKDAYS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2, "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
    "fri": 4, "friday": 4, "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}
# Only these labels legitimately start a new session. Anything else non-null
# in column 0 (e.g. '4-6x Weekly') is a note on the current block, not a new
# day — see module docstring.
_KNOWN_DAY_LABELS = set(_WEEKDAYS) | {"rehab"}
_WEEK_NUM_RE = re.compile(r"(\d+)")

COL_NAME, COL_VOLUME, COL_INTENSITY, COL_NOTES, COL_WEIGHT, COL_TR = 1, 2, 3, 4, 6, 7


def _program(path) -> ProgramRec:
    start, end = units.filename_date_range(Path(path).name)
    return ProgramRec(
        name=Path(path).stem, source_file=Path(path).name,
        program_type="strength", coach="Mikey Pyon", start_date=start, end_date=end,
    )


def _raw_week_anchor(grid) -> Optional[dt.date]:
    v = xlsx.cell(grid, 0, 0)
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return None


def _resolve_anchors(sheets_grids: List[tuple]) -> Dict[int, tuple]:
    """sheets_grids: [(block_index, grid, raw_value_at_0_0), ...] in sheet
    order. Returns {block_index: (anchor_date, is_interpolated, raw_cell_repr)}.

    Missing anchors are filled by interpolating from the nearest sheets (before
    and/or after) that DO have a real anchor, assuming one week per sheet —
    the only structurally sound assumption available since this layout is
    always one sheet per week. Interpolated anchors are flagged so callers can
    downgrade precision and note the corrupted source cell.
    """
    raw_anchors: Dict[int, dt.date] = {}
    raw_cells: Dict[int, object] = {}
    for idx, grid, raw_cell in sheets_grids:
        raw_cells[idx] = raw_cell
        a = _raw_week_anchor(grid)
        if a is not None:
            raw_anchors[idx] = a

    resolved: Dict[int, tuple] = {}
    indices = [idx for idx, _, _ in sheets_grids]
    for idx in indices:
        if idx in raw_anchors:
            resolved[idx] = (raw_anchors[idx], False, None)
            continue
        # Nearest known anchor before and after this sheet, by position.
        before = [(i, d) for i, d in raw_anchors.items() if i < idx]
        after = [(i, d) for i, d in raw_anchors.items() if i > idx]
        if before:
            ref_idx, ref_date = max(before, key=lambda t: t[0])
            anchor = ref_date + dt.timedelta(weeks=(idx - ref_idx))
        elif after:
            ref_idx, ref_date = min(after, key=lambda t: t[0])
            anchor = ref_date - dt.timedelta(weeks=(ref_idx - idx))
        else:
            anchor = None  # no anchor anywhere in the file — nothing to interpolate from
        resolved[idx] = (anchor, True, raw_cells.get(idx))
    return resolved


def _resolve_day_date(anchor: Optional[dt.date], day_label: str, anchor_is_interpolated: bool) -> tuple:
    """(date_iso_or_None, precision). Weekday labels resolve to an exact date
    only when the week's own anchor was read directly from the sheet — an
    interpolated anchor can only ever support 'week' precision, since the
    anchor itself is inferred, not observed."""
    key = day_label.strip().lower()
    if anchor is not None and key in _WEEKDAYS and not anchor_is_interpolated:
        offset = (_WEEKDAYS[key] - anchor.weekday()) % 7
        return (anchor + dt.timedelta(days=offset)).isoformat(), "exact"
    return (anchor.isoformat() if anchor else None), "week"


def parse(path) -> List[SessionRec]:
    program = _program(path)
    sessions: List[SessionRec] = []

    sheet_names = xlsx.sheet_names(path)
    grids = []
    for block_index, sheet in enumerate(sheet_names):
        grid = xlsx.load_grid(path, sheet)
        if reference_sheets.should_skip_sheet(sheet, grid):
            continue
        grids.append((block_index, sheet, grid, xlsx.cell(grid, 0, 0)))

    anchors = _resolve_anchors([(bi, g, raw) for bi, _, g, raw in grids])

    for block_index, sheet, grid, _raw in grids:
        anchor, is_interpolated, raw_cell = anchors[block_index]
        wm = _WEEK_NUM_RE.search(sheet)
        week_num = int(wm.group(1)) if wm else block_index + 1
        block = BlockRec(name=sheet, block_index=block_index, week_offset=week_num - 1)

        max_r = xlsx.max_row(grid)
        current: Optional[SessionRec] = None

        for r in range(0, max_r + 1):
            col0 = xlsx.cell_str(grid, r, 0)
            name = xlsx.cell_str(grid, r, COL_NAME)

            if col0 and col0.strip().lower() in _KNOWN_DAY_LABELS:
                day_label = col0
                date_iso, precision = _resolve_day_date(anchor, day_label, is_interpolated)
                current = SessionRec(
                    date=date_iso,
                    date_precision=precision,
                    activity_type="weight_training",
                    source=SOURCE,
                    source_id=f"{program.name}|{sheet}|{day_label}|{r}",
                    source_file=program.source_file,
                    source_layout=LAYOUT,
                    program=program,
                    block=block,
                )
                sessions.append(current)
                if day_label.strip().lower() not in _WEEKDAYS:
                    current.note_recs.append(
                        NoteRec(text=f"day label '{day_label}' (recurrence, not a single date)")
                    )
                if is_interpolated:
                    current.note_recs.append(
                        NoteRec(
                            text=f"week anchor interpolated from neighboring sheets — "
                                 f"this sheet's own date cell was invalid (raw value: {raw_cell!r})"
                        )
                    )
            elif col0:
                # Not a recognised day marker (e.g. '4-6x Weekly') — a note on
                # the CURRENT session, not a new one (see module docstring).
                if current is not None:
                    current.note_recs.append(NoteRec(text=f"column-0 note: {col0}"))

            if not name or current is None or name.lower() in ("lift", "exercise"):
                continue

            volume_c = xlsx.cell_str(grid, r, COL_VOLUME)
            intensity_c = xlsx.cell_str(grid, r, COL_INTENSITY)
            notes_c = xlsx.cell_str(grid, r, COL_NOTES)
            weight_c = xlsx.cell_str(grid, r, COL_WEIGHT)
            tr_c = xlsx.cell_str(grid, r, COL_TR)

            scheme = base.parse_set_scheme(volume_c) if volume_c else base.SetScheme(
                None, None, None, None, None, None, ""
            )
            sets_n = scheme.sets

            weight_list: List[float] = []
            if weight_c:
                if sets_n and sets_n > 1:
                    split = base.split_concatenated_weight(weight_c, sets_n)
                    weight_list = split if split else base.parse_number_list(weight_c) or [
                        base.parse_weight_token(weight_c).value
                    ]
                else:
                    wt = base.parse_weight_token(weight_c)
                    weight_list = [wt.value] if wt.value is not None else []

            # T-codes are opaque coaching shorthand — preserved as text, not
            # decoded into a numeric RPE/intensity (see module docstring).
            code_note = "; ".join(
                x for x in (
                    f"intensity={intensity_c}" if intensity_c else None,
                    f"TR={tr_c}" if tr_c else None,
                    notes_c,
                ) if x
            ) or None

            current.strength_sets.extend(
                base.build_sets_from_lists(
                    exercise_raw=name,
                    reps_list=[scheme.reps] if scheme.reps else [],
                    weight_list=weight_list,
                    unit="lb",
                    is_planned=False,
                    set_count=sets_n,
                    raw_value=f"{volume_c} | {weight_c}",
                    notes=code_note,
                )
            )

    return [s for s in sessions if s.strength_sets]
