"""Layout 6 — "PRs 15 Week" training-max / %-based log (1 file).

Each block sheet has TWO sections:
  1. A training-max % projection calculator (rows 0-12, cols 0-11) — a
     reference table, not session data. Skipped entirely.
  2. The real workout log (from row ~14 down): one DAY per row-band, with
     weeks 1-5 tiled HORIZONTALLY within that same band:

         (row)   Week 1        Week 2    Week 3    Week 4     Week 5
         (row+1) Day 1|Sets|Reps|Weight|RPE...  Sets|Reps...  ...  Day 1|Sets|Reps|Weight|RPE...
         (row+2) Comp Squat|1|4|155|6...          1|4|150|6.5...        Comp Squat|1|3|150|7...

     Critically: weeks 1-4 (columns 1, 10, 19, 28) share ONE exercise-name
     column — column 0 — they do NOT each have their own name column. Only the
     5th, standalone mini-table (column 38) has its own name column (37) and
     its own local day label (sometimes 'Day 1', sometimes a weekday name like
     'Monday' — either way, it's the same training day, just re-tabulated for
     print/reference, so it reuses the shared band's day number for dating).

     An earlier version of this parser required a 'Day N' marker in each
     week's OWN name column before accepting it as real log data. Since only
     columns 0 and 37 ever have that, it silently dropped weeks 2-4 in every
     sheet — a real bug, not a reflection of the program being under-logged.
     Verified: raw non-empty cell density is similar across all 4 block
     sheets, including 'Block 3 - Weeks 11-15', so the source data itself
     isn't sparse near the end of the program.

  Weight cells can be per-set lists ('35,35,35'). BE/TE/KG/Volume are derived
  columns (bodyweight-equivalent range, kg conversion, volume) we don't need —
  weight_kg is computed ourselves, so they're ignored.

Every block restarts its own 'Week 1' (verified empirically), so week numbers
are anchored with a cumulative per-sheet offset, same fix as Juggernaut/Idriss.
Dates are week/day labels -> date_precision='week'. These are logged actuals
-> is_planned=0.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .. import units
from ..records import BlockRec, ProgramRec, SessionRec
from . import base, reference_sheets, xlsx

SOURCE = "sheets"
LAYOUT = "prs"

WEEK_RE = re.compile(r"^\s*week\s*0*(\d+)\s*$", re.I)
DAY_RE = re.compile(r"^\s*day\s*0*(\d+)", re.I)


def _program(path) -> ProgramRec:
    start, end = units.filename_date_range(Path(path).name)
    return ProgramRec(
        name=Path(path).stem, source_file=Path(path).name,
        program_type="strength", start_date=start, end_date=end,
    )


def _session_date(start_iso: Optional[str], week: int, day: int) -> Optional[str]:
    if not start_iso:
        return None
    d = datetime.fromisoformat(start_iso)
    return (d + timedelta(weeks=week - 1, days=day - 1)).date().isoformat()


def _extract_sets(grid, r: int, wc: int) -> List:
    sets_c = xlsx.cell_str(grid, r, wc)
    reps_c = xlsx.cell_str(grid, r, wc + 1)
    weight_c = xlsx.cell_str(grid, r, wc + 2)
    rpe_c = xlsx.cell_str(grid, r, wc + 3)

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
    # 'RPE Last Set' is a bare number here (no '@'/'RPE' prefix like other
    # layouts), so try the prefixed form first, then fall back to a plain
    # number extraction (guards against the occasional '<6' or corrupted cell).
    rpe = None
    if rpe_c:
        rpe = base.parse_rpe(rpe_c)
        if rpe is None:
            m = re.search(r"\d+(?:\.\d+)?", rpe_c)
            rpe = float(m.group()) if m else None
    if not (sets_c or reps_c or weight_c):
        return []
    return base.build_sets_from_lists(
        exercise_raw="",  # filled in by caller
        reps_list=reps_list,
        weight_list=weight_list,
        unit=unit,
        is_planned=False,
        rpe=rpe,
        set_count=set_count,
        raw_value=" | ".join(x for x in (sets_c, reps_c, weight_c, rpe_c) if x),
    )


def parse(path) -> List[SessionRec]:
    program = _program(path)
    sessions: Dict[Tuple[str, int, int], SessionRec] = {}
    week_offset = 0

    for block_index, sheet in enumerate(xlsx.sheet_names(path)):
        grid = xlsx.load_grid(path, sheet)
        if reference_sheets.should_skip_sheet(sheet, grid):
            continue
        block = BlockRec(name=sheet, block_index=block_index, week_offset=week_offset)

        # Real log week-anchors only (excludes the %-calculator preamble):
        # accept a 'Week N' cell if the row below it, at THAT column's own
        # name-column position (c-1), holds a 'Sets'-style header OR the
        # column itself is part of a band whose shared name column (0) has a
        # 'Day N' marker one row below the anchor.
        raw_anchors = [(r, c, int(WEEK_RE.match(str(v)).group(1)))
                       for (r, c), v in grid.items() if WEEK_RE.match(str(v))]
        # A row is a real log band if col 0, one row below ANY anchor in that
        # row, holds a 'Day N' marker (the shared header for weeks 1-4).
        band_rows = sorted({r for r, c, _ in raw_anchors
                             if DAY_RE.match(xlsx.cell_str(grid, r + 1, 0) or "")})
        if not band_rows:
            continue
        anchors = [(r, c, w) for (r, c, w) in raw_anchors if r in band_rows]
        sheet_max_week = max(w for _, _, w in anchors)

        # Group anchors by row-band: all weeks logged for the SAME day.
        by_row: Dict[int, List[Tuple[int, int]]] = {}
        for r, c, w in anchors:
            by_row.setdefault(r, []).append((c, w))

        for wr in band_rows:
            week_cols = sorted(by_row[wr])  # [(col, week_num), ...] ascending
            day_row = wr + 1
            day_m = DAY_RE.match(xlsx.cell_str(grid, day_row, 0) or "")
            day_num = int(day_m.group(1)) if day_m else 1
            end_row = next((br for br in band_rows if br > wr), xlsx.max_row(grid) + 1)

            # All week-columns except the last share column 0 for exercise
            # names; the last (standalone mini-table) has its own name column
            # at wc-1 (verified empirically: cols 1,10,19,28 share col 0, only
            # the final column — e.g. 38 — has a name column of its own).
            for idx, (wc, week_num) in enumerate(week_cols):
                name_col = (wc - 1) if idx == len(week_cols) - 1 else 0
                global_week = week_offset + week_num

                key = (sheet, week_num, day_num)
                sess = SessionRec(
                    date=_session_date(program.start_date, global_week, day_num),
                    date_precision="week",
                    activity_type="weight_training",
                    source=SOURCE,
                    source_id=f"{program.name}|{sheet}|W{week_num}|D{day_num}",
                    source_file=program.source_file,
                    source_layout=LAYOUT,
                    program=program,
                    block=block,
                )

                for r in range(day_row + 1, end_row):
                    name = xlsx.cell_str(grid, r, name_col)
                    if not name:
                        continue
                    new_sets = _extract_sets(grid, r, wc)
                    for st in new_sets:
                        st.exercise_raw = name
                    sess.strength_sets.extend(new_sets)

                if sess.strength_sets:
                    sessions[key] = sess

        week_offset += sheet_max_week

    return list(sessions.values())
