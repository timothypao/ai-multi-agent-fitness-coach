"""Layout 2 — the 2019-2020 "Lifting Log" (1 file, 3 sheets, 2 sub-formats).

Two of its three sheets ('September 2019 - December 2019', 'January 2020 -
May 2020') are a free-form daily diary: one COLUMN per day (a real date in row
0), then a stream of lines that are either an exercise name ('Squat') or a set
line ('135lbs x 5', sometimes emoji-prefixed like '\U0001F4F8155lbs x 1'). A new
exercise name line switches context for subsequent set lines in that column.
Everything else (duration, bodyweight, credits, PR notes, long-dash separators)
is not a set and is preserved as a session note rather than dropped.

The third sheet ('Nuckols May 2020 - July 2020') is already a clean tabular
block: a date row followed by repeating 'Sets|Reps|Weight (lbs)|RPE' column
groups — handled directly, no stream parsing needed.

All dates here are real (openpyxl resolves them), so date_precision='exact'.
These are logged actuals -> is_planned=0.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .. import units
from ..records import NoteRec, ProgramRec, SessionRec, StrengthSetRec
from . import base, reference_sheets, xlsx

SOURCE = "sheets"
LAYOUT = "nuckols"

_SET_RE = re.compile(
    r"^\D*?(\d+(?:\.\d+)?)\s*lbs?\.?\s*[x×]\s*(\d+(?:\.\d+)?)"
    r"(?:\s*sets?\s*[x×]\s*(\d+(?:\.\d+)?)(?:\s*-\s*(\d+(?:\.\d+)?))?)?",
    re.I,
)
_SEPARATOR_RE = re.compile(r"^[—\-\s]+$")  # runs of em-dashes / hyphens
_RPE_TOKEN_RE = re.compile(r"\bRP(?:E)?\s*(\d+(?:\.\d+)?)\b", re.I)


def _program(path) -> ProgramRec:
    start, end = units.filename_date_range(Path(path).name)
    return ProgramRec(
        name=Path(path).stem, source_file=Path(path).name,
        program_type="strength", start_date=start, end_date=end,
    )


def _iso(v) -> Optional[str]:
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return None


# ── Sub-format A: free-form diary (Sep-Dec 2019, Jan-May 2020) ────────────────
def _parse_diary_sheet(grid, sheet: str, program: ProgramRec) -> List[SessionRec]:
    max_r = xlsx.max_row(grid)
    max_c = max((c for _, c in grid), default=-1)
    sessions: List[SessionRec] = []

    for c in range(max_c + 1):
        date_iso = _iso(xlsx.cell(grid, 0, c))
        if date_iso is None:
            continue
        sess = SessionRec(
            date=date_iso,
            date_precision="exact",
            activity_type="weight_training",
            source=SOURCE,
            source_id=f"{program.name}|{sheet}|col{c}|{date_iso}",
            source_file=program.source_file,
            source_layout=LAYOUT,
            program=program,
        )
        current_exercise: Optional[str] = None
        set_index_by_exercise: Dict[str, int] = {}

        for r in range(1, max_r + 1):
            text = xlsx.cell_str(grid, r, c)
            if not text or _SEPARATOR_RE.match(text):
                continue

            m = _SET_RE.match(text)
            if m and current_exercise:
                weight = float(m.group(1))
                rpe_m = _RPE_TOKEN_RE.search(text)
                rpe = float(rpe_m.group(1)) if rpe_m else None

                if m.group(3):
                    # 'Wlbs x N sets x M[-M2]' — group(2) is the SET COUNT,
                    # group(3)/(4) the actual reps-per-set (range midpoint if
                    # given). An earlier version stored group(2) [the set
                    # count] as if it were reps and silently discarded the
                    # real per-set reps value entirely.
                    n_sets = int(float(m.group(2)))
                    reps_lo = float(m.group(3))
                    reps = (reps_lo + float(m.group(4))) / 2 if m.group(4) else reps_lo
                else:
                    n_sets = 1
                    reps = float(m.group(2))

                for _ in range(n_sets):
                    idx = set_index_by_exercise.get(current_exercise, 0) + 1
                    set_index_by_exercise[current_exercise] = idx
                    sess.strength_sets.append(
                        StrengthSetRec(
                            set_index=idx,
                            exercise_raw=current_exercise,
                            reps=reps,
                            weight_orig=weight,
                            unit_orig="lb",
                            weight_kg=units.lb_to_kg(weight),
                            rpe=rpe,
                            is_planned=False,
                            is_inferred_set=n_sets > 1,
                            raw_value=text,
                        )
                    )
            elif not m and 2 <= len(text) <= 40 and not text.lower().startswith(("cred", "(")):
                # A short, non-set, non-credit line = a new exercise name.
                current_exercise = text.strip()
            else:
                # Duration/bodyweight header cells, PR notes, credits, parentheticals.
                sess.note_recs.append(NoteRec(text=text, entity_type="session"))

        if sess.strength_sets:
            sessions.append(sess)
    return sessions


# ── Sub-format B: clean tabular block (Nuckols May-Jul 2020) ──────────────────
def _parse_tabular_sheet(grid, sheet: str, program: ProgramRec) -> List[SessionRec]:
    max_r = xlsx.max_row(grid)
    max_c = max((c for _, c in grid), default=-1)
    sessions: List[SessionRec] = []
    r = 0
    while r <= max_r:
        date_iso = _iso(xlsx.cell(grid, r, 0))
        if date_iso is None:
            r += 1
            continue
        sess = SessionRec(
            date=date_iso, date_precision="exact", activity_type="weight_training",
            source=SOURCE, source_id=f"{program.name}|{sheet}|{date_iso}",
            source_file=program.source_file, source_layout=LAYOUT, program=program,
        )
        r += 1  # move past date row into 'Sets|Reps|Weight|RPE' header
        if xlsx.cell_str(grid, r, 1) and xlsx.cell_str(grid, r, 1).lower() == "sets":
            r += 1
        current_exercise: Optional[str] = None
        set_index = 0
        while r <= max_r and _iso(xlsx.cell(grid, r, 0)) is None:
            name = xlsx.cell_str(grid, r, 0)
            sets_c = xlsx.cell_str(grid, r, 1)
            reps_c = xlsx.cell_str(grid, r, 2)
            weight_c = xlsx.cell_str(grid, r, 3)
            rpe_c = xlsx.cell_str(grid, r, 4)
            if name:
                current_exercise = name
                set_index = 0
            if current_exercise and (reps_c or weight_c):
                rpe = None
                if rpe_c:
                    rm = _RPE_TOKEN_RE.search(rpe_c) or re.search(r"(\d+(?:\.\d+)?)", rpe_c)
                    rpe = float(rm.group(1)) if rm else None
                # Weight/reps cells may hold a comma list (a rep cluster across
                # sets), so explode through the shared list builder.
                is_bw = bool(weight_c) and weight_c.strip().lower() in ("bw", "bodyweight")
                weight_list = [] if is_bw else base.parse_number_list(weight_c) if weight_c else []
                reps_list = base.parse_number_list(reps_c) if reps_c else []
                new_sets = base.build_sets_from_lists(
                    exercise_raw=current_exercise,
                    reps_list=reps_list,
                    weight_list=weight_list,
                    unit="bw" if is_bw else "lb",
                    is_planned=False,
                    rpe=rpe,
                    raw_value=" | ".join(x for x in (sets_c, reps_c, weight_c, rpe_c) if x),
                )
                for st in new_sets:
                    set_index += 1
                    st.set_index = set_index
                sess.strength_sets.extend(new_sets)
            r += 1
        if sess.strength_sets:
            sessions.append(sess)
    return sessions


def parse(path) -> List[SessionRec]:
    program = _program(path)
    sessions: List[SessionRec] = []
    for sheet in xlsx.sheet_names(path):
        # Nuckols anchors by raw Excel dates, not Day/Week labels, so only the
        # name-based guard applies (see reference_sheets module docstring).
        if reference_sheets.is_known_reference_sheet(sheet):
            continue
        grid = xlsx.load_grid(path, sheet)
        if not grid:
            continue
        # The clean sub-format has 'Sets' as the header directly right of the date.
        is_tabular = (xlsx.cell_str(grid, 0, 1) or "").lower() == "sets"
        if is_tabular:
            sessions.extend(_parse_tabular_sheet(grid, sheet, program))
        else:
            sessions.extend(_parse_diary_sheet(grid, sheet, program))
    return sessions
