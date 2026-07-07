"""Shared guard against non-training reference/calculator sheets.

Every layout file examined so far has at least one sheet that isn't session
data: a 1RM/training-max calculator (Candito's 'Inputs', PRs' 'RPE Chart'/'RPE
Calculator'), an athlete-profile summary (Idriss's 'Athlete Profile'), a
max-tracking cover sheet (Juggernaut's 'Max!'/'Ending'), a competition-prep
percentage table (Mikey Pyon's 'Comp'), or a reusable template/progression key
(JPG's 'JPG Template'/'Progressive Overload'). Each of these has, at some
point, been the cause of a real contamination bug when a layout parser had no
skip logic for it — most seriously, Mikey Pyon's 'Comp' sheet got ingested as
real training days, turning training-max weight VALUES into fake exercise
NAMES.

This module centralizes the skip logic so it's declared once, in one place,
and applied by every layout parser — instead of each parser growing its own
one-off `_SKIP_SHEETS` set that only covers sheets already discovered by hand.
Extend ``KNOWN_REFERENCE_SHEETS`` whenever a new reference-sheet name turns up.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Tuple

# Known non-training sheet names across every file seen so far (exact,
# case-insensitive match on the whole sheet name).
KNOWN_REFERENCE_SHEETS = {
    "inputs",
    "athlete profile",
    "max!",
    "ending",
    "rpe chart",
    "rpe calculator",
    "comp",
    "jpg template",
    "progressive overload",
}

_WEEKDAY_RE = re.compile(r"^\s*(mon|tue|wed|thu|fri|sat|sun)", re.I)
_DAY_RE = re.compile(r"^\s*day\s*\d+", re.I)
_WEEK_RE = re.compile(r"^\s*week\s*\d+", re.I)


def is_known_reference_sheet(name: str) -> bool:
    return name.strip().lower() in KNOWN_REFERENCE_SHEETS


def has_training_day_markers(grid: Dict[Tuple[int, int], Any]) -> bool:
    """True if the sheet contains at least one recognisable training-day
    anchor ('Day N', 'Week N', or a weekday name) anywhere in its cells.
    Sheets with none of these are reference/calculator material regardless of
    their name — this is the fallback that catches the NEXT unnamed
    calculator tab, not just the ones already seen."""
    for v in grid.values():
        s = str(v)
        if _DAY_RE.match(s) or _WEEK_RE.match(s) or _WEEKDAY_RE.match(s):
            return True
    return False


def should_skip_sheet(name: str, grid: Dict[Tuple[int, int], Any]) -> bool:
    """Combined guard: skip a sheet if its name is a known reference sheet, OR
    it has no content, OR its content has no training-day markers at all."""
    if is_known_reference_sheet(name):
        return True
    if not grid:
        return True
    return not has_training_day_markers(grid)
