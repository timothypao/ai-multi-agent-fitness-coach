"""Layout 3 — Juggernaut Method phase grid (1 file).

Weeks tile horizontally in 7-column strides (6 data cols + spacer), each headed
'Week N: <phase>' then a 'Lift | Set, Rep, Load | Weight/ RPE' column header.
Days stack vertically under 'Day N' markers. Main lifts appear as a two-row
pair:

    Comp Squat | 4 x 8 @ 65%     | 100 | # Reps Performed | Difference | Updated…   <- planned
    Deadlift   | 65%+ @ RPE 8    | 100 | 10.0             | 2          | 110        <- actual

Row 1 is the prescription (exploded via expand_scheme, is_planned=1). Row 2
records what the AMRAP/top set actually produced: reps performed at that
weight (is_planned=0, single set — the per-set breakdown for the fixed sets
before the AMRAP set isn't recorded in this template, only the top set is).

Pairing is detected by the LITERAL '# Reps Performed'/'# +Reps Performed'
header text in row 1's reps-performed column, followed by a numeric value in
the same column on row 2 — NOT by the two rows sharing an identical exercise
name. An earlier version required exact name equality, which silently broke
on Deadlift's variant naming (planned row says 'Deadlift (Straps)' or
'Deadlift (Hook 1st set, then straps)'; the actual row underneath just says
'Deadlift') — the real logged outcome (verified: 10 reps @ 100lb, 5 reps @
110lb) was being discarded and replaced with a contentless placeholder. Now:
both the planned and actual sets are stored under the PLANNED row's (more
descriptive) exercise_raw, so 'told vs did' self-joins on exercise_raw still
work, and if the actual row's own name differs, that's preserved verbatim in
its notes rather than silently dropped.

When a pair-header is found but no matching numeric row follows (a test/deload
week where the outcome was apparently never logged), the planned prescription
is still stored, but flagged in notes as "no actual/performance row found" —
never silently left looking like an ordinary, fully-realized prescription.

Accessories are single rows: 'Quad extension | 3 x 15 @ RPE 9 | 250' (planned
only) or 'Lying Hamstring | 4 x 20 @ RPE 8 | 70,60,50,50' (a real per-set
weight log — the presence of a comma-separated weight list is what
distinguishes a logged accessory from a purely prescribed one). If such a
single row ALSO carries a bare number in the reps-performed column (e.g.
'Chin Ups | 3 x @ RPE 7 | BW | 8.0'), that number's meaning can't be
determined from the sheet's structure alone (it isn't part of a labeled pair) —
it is preserved verbatim in notes rather than silently discarded or guessed at.

Dates are week/day labels -> date_precision='week', anchored to the filename's
program start.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .. import units
from ..records import BlockRec, ProgramRec, SessionRec, StrengthSetRec
from . import base, reference_sheets, xlsx

SOURCE = "sheets"
LAYOUT = "juggernaut"

WEEK_RE = re.compile(r"^\s*week\s*0*(\d+)", re.I)
DAY_RE = re.compile(r"^\s*day\s*0*(\d+)", re.I)
_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_REPS_PERFORMED_RE = re.compile(r"reps\s*performed", re.I)


def _program(path) -> ProgramRec:
    start, end = units.filename_date_range(Path(path).name)
    return ProgramRec(
        name=Path(path).stem, source_file=Path(path).name,
        program_type="strength", coach="Juggernaut Method", start_date=start, end_date=end,
    )


def _session_date(start_iso: Optional[str], week: int, day: int) -> Optional[str]:
    if not start_iso:
        return None
    d = datetime.fromisoformat(start_iso)
    return (d + timedelta(weeks=week - 1, days=day - 1)).date().isoformat()


def _is_num(s: Optional[str]) -> bool:
    return bool(s and _NUM_RE.match(s.strip()))


def parse(path) -> List[SessionRec]:
    program = _program(path)
    # Session key is scoped per (sheet, week, day): every phase sheet restarts
    # its own 'Week 1', so week numbers are NOT globally unique across phases.
    sessions: Dict[Tuple[str, int, int], SessionRec] = {}
    week_offset = 0  # cumulative weeks consumed by prior phase sheets

    for block_index, sheet in enumerate(xlsx.sheet_names(path)):
        grid = xlsx.load_grid(path, sheet)
        if reference_sheets.should_skip_sheet(sheet, grid):
            continue
        max_r = xlsx.max_row(grid)
        block = BlockRec(name=sheet, block_index=block_index, week_offset=week_offset)

        anchors = [(r, c, int(WEEK_RE.match(str(v)).group(1)))
                   for (r, c), v in grid.items() if WEEK_RE.match(str(v))]
        if not anchors:
            continue
        band_rows = sorted({r for r, _, _ in anchors})
        sheet_max_week = max(w for _, _, w in anchors)

        for (wr, wc, week_num) in anchors:
            end_row = next((br for br in band_rows if br > wr), max_r + 1)
            current_day: Optional[int] = None
            r = wr + 1
            while r < end_row:
                name = xlsx.cell_str(grid, r, wc)
                if name is None:
                    r += 1
                    continue
                dm = DAY_RE.match(name)
                if dm:
                    current_day = int(dm.group(1))
                    r += 1
                    continue
                if name.lower() in ("lift", "rest") or current_day is None:
                    r += 1
                    continue

                scheme_c = xlsx.cell_str(grid, r, wc + 1)
                weight_c = xlsx.cell_str(grid, r, wc + 2)
                reps_perf_c = xlsx.cell_str(grid, r, wc + 3)

                key = (sheet, week_num, current_day)
                if key not in sessions:
                    global_week = week_offset + week_num
                    sessions[key] = SessionRec(
                        date=_session_date(program.start_date, global_week, current_day),
                        date_precision="week",
                        activity_type="weight_training",
                        source=SOURCE,
                        source_id=f"{program.name}|{sheet}|W{week_num}|D{current_day}",
                        source_file=program.source_file,
                        source_layout=LAYOUT,
                        program=program,
                        block=block,
                    )
                sess = sessions[key]

                # A main-lift pair: this row's reps_perf cell is the LITERAL
                # '# Reps Performed' header (not merely "any non-numeric
                # text" — tightened so it can't misfire on an accessory row
                # whose 4th column happens to hold non-numeric text for some
                # other reason), and the row below has a numeric value there.
                # Exercise-name equality is deliberately NOT required (see
                # module docstring — Deadlift's variant naming broke that).
                next_name = xlsx.cell_str(grid, r + 1, wc)
                next_reps_perf = xlsx.cell_str(grid, r + 1, wc + 3)
                is_pair_header = bool(reps_perf_c and _REPS_PERFORMED_RE.search(reps_perf_c))
                is_pair = is_pair_header and next_name and _is_num(next_reps_perf)

                scheme = base.parse_set_scheme(scheme_c) if scheme_c else base.SetScheme(
                    None, None, None, None, None, None, ""
                )
                wt = base.parse_weight_token(weight_c) if weight_c else base.WeightToken(None, "lb")
                unit = wt.unit if wt.unit in ("lb", "kg", "bw", "plates") else "lb"

                if is_pair:
                    # Row r = planned prescription.
                    sess.strength_sets.extend(
                        base.expand_scheme(
                            exercise_raw=name, scheme=scheme, weight=wt.value, unit=unit,
                            is_planned=True, raw_value=f"{scheme_c} | {weight_c}",
                        )
                    )
                    # Row r+1 = actual top-set outcome. Stored under the
                    # PLANNED row's name so 'told vs did' self-joins on
                    # exercise_raw still work; if the actual row's own name
                    # differs, that's preserved verbatim, not discarded.
                    act_weight_c = xlsx.cell_str(grid, r + 1, wc + 2)
                    act_wt = base.parse_weight_token(act_weight_c) if act_weight_c else wt
                    act_unit = act_wt.unit if act_wt.unit in ("lb", "kg", "bw", "plates") else "lb"
                    diff_c = xlsx.cell_str(grid, r + 1, wc + 4)
                    updated_max_c = xlsx.cell_str(grid, r + 1, wc + 5)
                    name_note = f"; actual row logged as {next_name!r}" if next_name != name else ""
                    sess.strength_sets.append(
                        StrengthSetRec(
                            set_index=1,
                            exercise_raw=name,
                            reps=float(next_reps_perf),
                            weight_orig=act_wt.value,
                            unit_orig=act_unit,
                            weight_kg=units.to_kg(act_wt.value, act_unit),
                            is_planned=False,
                            raw_value=f"reps_performed={next_reps_perf}",
                            notes=(
                                f"top-set AMRAP outcome; diff={diff_c}; "
                                f"updated_max={updated_max_c}{name_note}"
                            ),
                        )
                    )
                    r += 2
                    continue

                if is_pair_header:
                    # A pair-header exists, but no matching actual row
                    # followed (a test/deload week where the outcome was
                    # apparently never logged) — keep the prescription, but
                    # flag honestly rather than let it look like an ordinary,
                    # fully-realized single-set entry.
                    sess.strength_sets.extend(
                        base.expand_scheme(
                            exercise_raw=name, scheme=scheme, weight=wt.value, unit=unit,
                            is_planned=True, raw_value=f"{scheme_c} | {weight_c}",
                            notes="pair-header present but no actual/performance row found "
                                  "beneath it — outcome was apparently never logged",
                        )
                    )
                    r += 1
                    continue

                # Single row: planned scheme, unless the weight cell is a
                # comma-separated per-set log (a real weight was recorded).
                weight_list = base.parse_number_list(weight_c) if weight_c else []
                # A bare number in the reps-performed column on a row that is
                # NOT a labeled pair has no determinable meaning from sheet
                # structure alone — preserve it, don't guess which field it
                # belongs to (see module docstring's 'Chin Ups' example).
                stray_note = (
                    f"unlabeled value in reps-performed column: {reps_perf_c} "
                    f"(meaning not determinable from sheet structure — preserved, not assigned)"
                    if reps_perf_c and _is_num(reps_perf_c) else None
                )
                if len(weight_list) > 1:
                    sess.strength_sets.extend(
                        base.build_sets_from_lists(
                            exercise_raw=name,
                            reps_list=[scheme.reps] if scheme.reps else [],
                            weight_list=weight_list,
                            unit=unit,
                            is_planned=False,
                            rpe=scheme.rpe,
                            set_count=len(weight_list),
                            raw_value=f"{scheme_c} | {weight_c}",
                            notes="; ".join(x for x in (
                                "reps assumed from prescribed scheme (only weight was logged per-set)",
                                stray_note,
                            ) if x),
                        )
                    )
                else:
                    sess.strength_sets.extend(
                        base.expand_scheme(
                            exercise_raw=name, scheme=scheme, weight=wt.value, unit=unit,
                            is_planned=True, raw_value=f"{scheme_c} | {weight_c}",
                            notes=stray_note,
                        )
                    )
                r += 1

        week_offset += sheet_max_week

    return [s for s in sessions.values() if s.strength_sets]
