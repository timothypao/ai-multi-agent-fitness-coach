"""Shared cell-DSL parsing for the Excel layout parsers.

The training logs pack a compact DSL into single cells:

    '4 x 8 @ 65%'      4 sets of 8 at 65% of 1RM        (prescription)
    '3 x 12-15'        3 sets of 12–15 reps
    '100 x6 (4)'       100 lb for 6 reps, note '(4)'    (performed, Candito)
    '100,150,150,120'  per-set weights
    '10,7,7,7'         per-set reps
    '10+10+5'          a cluster / superset of reps
    '60(x2)'           60 lb per hand (a pair of dumbbells)
    '200/90'          an lb/kg pair (take the lb figure)
    'BW'               bodyweight
    '@4-5' / 'RPE 8'   RPE (a range averages to its midpoint)
    '3x5 T3'           Mikey-Pyon coded set (T-designation ignored here)

Everything here is deterministic token parsing. The layout parsers navigate the
grid and hand cells to these helpers; this module never sees a spreadsheet.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

from ..records import StrengthSetRec
from .. import units


# ── Scalar token parsers ──────────────────────────────────────────────────────
def parse_percent(text) -> Optional[float]:
    """'@ 65%' -> 65.0"""
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", str(text or ""))
    return float(m.group(1)) if m else None


def parse_rpe(text) -> Optional[float]:
    """Extract an RPE from 'RPE 8', '@6', '@4-5' (-> midpoint).

    A number that is really an intensity percent ('@ 65%') is NOT an RPE — the
    ``\\b`` before the negative lookahead keeps '65%' from degrading to '6'.
    """
    m = re.search(
        r"(?:rpe\s*|@\s*)(\d+(?:\.\d+)?)\b(?:\s*-\s*(\d+(?:\.\d+)?))?(?!\s*%)",
        str(text or ""),
        re.I,
    )
    if not m:
        return None
    lo = float(m.group(1))
    if m.group(2):
        return round((lo + float(m.group(2))) / 2, 2)
    return lo


def parse_number_list(text) -> List[float]:
    """'100,150,150,120' or '10+10+5' -> list of floats (comma or plus separated)."""
    if text is None:
        return []
    out: List[float] = []
    for tok in re.split(r"[,+]", str(text)):
        m = re.search(r"-?\d+(?:\.\d+)?", tok)
        if m:
            out.append(float(m.group()))
    return out


def _paren_note(s: str) -> Optional[str]:
    m = re.search(r"\(([^)]*)\)", s)
    return m.group(1) if m else None


@dataclass
class WeightToken:
    value: Optional[float]      # numeric weight in its original unit
    unit: str                   # 'lb' | 'kg' | 'bw' | 'plates' | 'unknown'
    per_side: bool = False      # True for '(x2)' dumbbell-per-hand notation
    note: Optional[str] = None


def parse_weight_token(text, default_unit: str = "lb") -> WeightToken:
    """Parse a weight cell into a normalised token.

    * 'BW'         -> bodyweight (no number)
    * '200/90'    -> lb/kg pair, keep the lb figure (200)
    * '60(x2)'     -> 60 per hand, per_side=True
    * '2 plates'   -> unit 'plates' (not convertible; caller keeps raw)
    * '100'        -> 100 in ``default_unit``
    """
    if text is None:
        return WeightToken(None, "unknown")
    s = str(text).strip()
    if s == "":
        return WeightToken(None, "unknown")
    if re.fullmatch(r"bw", s, re.I) or re.search(r"\bbw\b", s, re.I):
        return WeightToken(None, "bw", note=s)
    if re.search(r"plate", s, re.I):
        m = re.search(r"(\d+(?:\.\d+)?)", s)
        return WeightToken(float(m.group(1)) if m else None, "plates", note=s)
    # lb/kg pair like '200/90' — the first number is pounds.
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", s)
    if m:
        return WeightToken(float(m.group(1)), "lb", note=f"lb/kg pair: {s}")
    per_side = bool(re.search(r"\(\s*x?\s*2\s*\)", s, re.I))
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    value = float(m.group(1)) if m else None
    return WeightToken(value, default_unit, per_side=per_side, note=_paren_note(s))


def split_concatenated_weight(raw: str, n: int) -> Optional[List[float]]:
    """A spreadsheet artefact: N per-set weights got concatenated into one
    number with no separator ('200190190' for 3 sets of ~190-200 lb).

    Recovered by splitting into ``n`` equal 3-digit chunks when the digit count
    matches exactly and every chunk falls in a plausible barbell-weight range —
    otherwise returns None so the caller falls back to treating it as a single
    (probably wrong, but at least not fabricated) value.
    """
    digits = raw.strip().split(".")[0]
    if not digits.isdigit() or n <= 1 or len(digits) != 3 * n:
        return None
    chunks = [digits[i : i + 3] for i in range(0, len(digits), 3)]
    values = [float(c) for c in chunks]
    return values if all(40 <= v <= 600 for v in values) else None


def parse_reps_token(text) -> Tuple[Optional[float], Optional[str]]:
    """A rep cell like 'x6', 'x6 (4)', '10', '8 ish' -> (reps, parenthetical note)."""
    if text is None:
        return None, None
    s = str(text).strip()
    note = _paren_note(s)
    m = re.search(r"x?\s*(\d+(?:\.\d+)?)", s, re.I)
    reps = float(m.group(1)) if m else None
    return reps, note


def parse_weight_reps(text) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    """Combined weight+reps cell, e.g. '100 x6 (4)' -> (100.0, 6.0, '4')."""
    s = str(text or "")
    note = _paren_note(s)
    mw = re.match(r"\s*(\d+(?:\.\d+)?)", s)
    weight = float(mw.group(1)) if mw else None
    mr = re.search(r"x\s*(\d+(?:\.\d+)?)", s, re.I)
    reps = float(mr.group(1)) if mr else None
    return weight, reps, note


# ── Set-scheme (N x M @ intensity) ────────────────────────────────────────────
@dataclass
class SetScheme:
    sets: Optional[int]
    reps: Optional[float]           # single target (midpoint if a range)
    reps_low: Optional[int]
    reps_high: Optional[int]
    intensity_pct: Optional[float]
    rpe: Optional[float]
    raw: str


def parse_set_scheme(text) -> SetScheme:
    """'4 x 8 @ 65%' / '3 x 12-15' / '3x5 T3' -> a structured SetScheme."""
    s = str(text or "")
    sets = reps = reps_low = reps_high = None
    m = re.search(r"(\d+)\s*[xX]\s*(\d+)(?:\s*-\s*(\d+))?", s)
    if m:
        sets = int(m.group(1))
        reps_low = int(m.group(2))
        if m.group(3):
            reps_high = int(m.group(3))
            reps = (reps_low + reps_high) / 2
        else:
            reps = float(reps_low)
    return SetScheme(
        sets=sets,
        reps=reps,
        reps_low=reps_low,
        reps_high=reps_high,
        intensity_pct=parse_percent(s),
        rpe=parse_rpe(s),
        raw=s,
    )


# ── Builders: produce StrengthSetRec lists ────────────────────────────────────
def _kg(value: Optional[float], unit: str) -> Optional[float]:
    return units.to_kg(value, unit)


def expand_scheme(
    exercise_raw: str,
    scheme: SetScheme,
    weight: Optional[float] = None,
    unit: str = "lb",
    is_planned: bool = True,
    raw_value: Optional[str] = None,
    notes: Optional[str] = None,
) -> List[StrengthSetRec]:
    """Explode 'N x M' into N StrengthSetRec (flagged is_inferred_set — the
    per-set rows were inferred from shorthand, not individually logged)."""
    n = scheme.sets or 1
    sets: List[StrengthSetRec] = []
    for i in range(1, n + 1):
        sets.append(
            StrengthSetRec(
                set_index=i,
                exercise_raw=exercise_raw,
                reps=scheme.reps,
                weight_orig=weight,
                unit_orig=unit,
                weight_kg=_kg(weight, unit),
                rpe=scheme.rpe,
                is_planned=is_planned,
                is_inferred_set=(scheme.sets or 0) > 1,
                raw_value=raw_value if raw_value is not None else scheme.raw,
                notes=notes,
            )
        )
    return sets


def build_sets_from_lists(
    exercise_raw: str,
    reps_list: Optional[List[float]] = None,
    weight_list: Optional[List[float]] = None,
    unit: str = "lb",
    is_planned: bool = False,
    rpe: Optional[float] = None,
    set_count: Optional[int] = None,
    raw_value: Optional[str] = None,
    notes: Optional[str] = None,
) -> List[StrengthSetRec]:
    """Build explicit per-set rows from parallel rep/weight lists.

    Singleton lists broadcast across the set count (a single weight applied to
    several rep entries, or vice versa). ``set_count`` forces the number of sets
    when the ``Sets`` column says e.g. 4 but only one rep/weight value is given.
    These are real logged sets, so is_inferred_set stays False.
    """
    reps_list = reps_list or []
    weight_list = weight_list or []
    n = max(len(reps_list), len(weight_list), set_count or 0, 1)

    def pick(lst, i):
        if not lst:
            return None
        return lst[i] if i < len(lst) else (lst[0] if len(lst) == 1 else None)

    sets: List[StrengthSetRec] = []
    for i in range(n):
        w = pick(weight_list, i)
        r = pick(reps_list, i)
        sets.append(
            StrengthSetRec(
                set_index=i + 1,
                exercise_raw=exercise_raw,
                reps=r,
                weight_orig=w,
                unit_orig=unit,
                weight_kg=_kg(w, unit),
                rpe=rpe,
                is_planned=is_planned,
                is_inferred_set=False,
                raw_value=raw_value,
                notes=notes,
            )
        )
    return sets
