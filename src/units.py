"""Unit + date normalisation helpers.

Two kinds of normalisation live here, both *mechanical / deterministic*:
  - unit conversions (lb<->kg, mile<->metre, speed->pace)
  - date parsing (Excel serials, Strava's text stamps, program date ranges from
    filenames)

Semantic normalisation (mapping raw exercise names to canonical ones) is a
separate, judgement-heavy concern handled later via the ``exercise_map`` table —
it deliberately does NOT live here.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Optional, Tuple

# ── Weight ───────────────────────────────────────────────────────────────────
LB_PER_KG = 2.2046226218


def lb_to_kg(pounds: Optional[float]) -> Optional[float]:
    if pounds is None:
        return None
    return round(pounds / LB_PER_KG, 4)


def kg_to_lb(kg: Optional[float]) -> Optional[float]:
    if kg is None:
        return None
    return round(kg * LB_PER_KG, 4)


def to_kg(value: Optional[float], unit: Optional[str]) -> Optional[float]:
    """Normalise a weight to kilograms given its original unit ('lb'|'kg')."""
    if value is None:
        return None
    u = (unit or "").strip().lower()
    if u in ("lb", "lbs", "pound", "pounds"):
        return lb_to_kg(value)
    if u in ("kg", "kgs", "kilogram", "kilograms"):
        return round(float(value), 4)
    # Unknown unit (e.g. bodyweight 'bw', 'plates') — caller keeps orig, no kg.
    return None


# ── Distance ─────────────────────────────────────────────────────────────────
M_PER_MILE = 1609.344


def mi_to_m(miles: Optional[float]) -> Optional[float]:
    if miles is None:
        return None
    return round(miles * M_PER_MILE, 2)


def m_to_mi(metres: Optional[float]) -> Optional[float]:
    if metres is None:
        return None
    return round(metres / M_PER_MILE, 4)


# ── Pace / speed ─────────────────────────────────────────────────────────────
def speed_ms_to_pace_s_per_km(speed_ms: Optional[float]) -> Optional[float]:
    """Average speed in m/s -> pace in seconds per kilometre."""
    if not speed_ms or speed_ms <= 0:
        return None
    return round(1000.0 / speed_ms, 2)


def distance_time_to_pace_s_per_km(
    distance_m: Optional[float], duration_s: Optional[float]
) -> Optional[float]:
    if not distance_m or distance_m <= 0 or not duration_s:
        return None
    return round(duration_s / (distance_m / 1000.0), 2)


def parse_duration_to_seconds(text: Optional[str]) -> Optional[int]:
    """Parse 'MM:SS', 'H:MM:SS', or '37:41 min' style strings into seconds."""
    if text is None:
        return None
    s = str(text).strip().lower().replace("min", "").replace("hr", "").strip()
    if not s:
        return None
    # Pure number of minutes (e.g. "45")
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return int(round(float(s) * 60))
    parts = s.split(":")
    try:
        parts = [float(p) for p in parts]
    except ValueError:
        return None
    if len(parts) == 2:  # MM:SS
        return int(round(parts[0] * 60 + parts[1]))
    if len(parts) == 3:  # H:MM:SS
        return int(round(parts[0] * 3600 + parts[1] * 60 + parts[2]))
    return None


# ── Dates ────────────────────────────────────────────────────────────────────
# Excel's day 0 is 1899-12-30 (the extra day accounts for Excel's fictional
# 1900 leap year), so a serial maps directly onto that epoch.
_EXCEL_EPOCH = datetime(1899, 12, 30)


def excel_serial_to_date(serial: Optional[float]) -> Optional[str]:
    """Excel serial number -> ISO date string 'YYYY-MM-DD' (None if implausible)."""
    if serial is None:
        return None
    try:
        serial = float(serial)
    except (TypeError, ValueError):
        return None
    # Guard against non-date numbers slipping in (e.g. mangled weight cells).
    # ~2010-01-01 (40179) .. ~2030-01-01 (47484) covers this athlete's history.
    if not (36000 <= serial <= 48000):
        return None
    return (_EXCEL_EPOCH + timedelta(days=int(serial))).date().isoformat()


def parse_strava_datetime(text: Optional[str]) -> Optional[str]:
    """'Jul 5, 2026, 11:17:22 PM' -> ISO 'YYYY-MM-DDTHH:MM:SS'."""
    if not text:
        return None
    try:
        dt = datetime.strptime(text.strip(), "%b %d, %Y, %I:%M:%S %p")
    except ValueError:
        return None
    return dt.isoformat()


def strava_date_only(text: Optional[str]) -> Optional[str]:
    iso = parse_strava_datetime(text)
    return iso.split("T")[0] if iso else None


def filename_date_range(filename: str) -> Tuple[Optional[str], Optional[str]]:
    """Best-effort program start/end (ISO 'YYYY-MM-01') from a log filename.

    Handles the observed prefix styles:
      '2019-9-2020-7 …'       -> 2019-09-01 .. 2020-07-01
      '2020-11-2021-1 …'      -> 2020-11-01 .. 2021-01-01
      '2023-12-2024-3 …'      -> 2023-12-01 .. 2024-03-01
      '2021-2-3 …'            -> 2021-02-01 .. 2021-03-01  (same year, M-M)
      '2025-2026 …'           -> 2025-01-01 .. 2026-12-01  (year-year)
      '2024-3-12 …'           -> 2024-03-01 .. 2024-12-01  (same year, M-M)
      '2020-10-Fail … '       -> 2020-10-01 .. None        (single Y-M)
    """
    name = filename.strip()

    def iso(y: int, m: int) -> str:
        return f"{y:04d}-{m:02d}-01"

    # YYYY-M-YYYY-M
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{4})-(\d{1,2})\b", name)
    if m:
        y1, m1, y2, m2 = (int(g) for g in m.groups())
        return iso(y1, m1), iso(y2, m2)

    # YYYY-YYYY  (year range, no months)
    m = re.match(r"^(\d{4})-(\d{4})\b", name)
    if m:
        y1, y2 = int(m.group(1)), int(m.group(2))
        return iso(y1, 1), iso(y2, 12)

    # YYYY-M-M  (same year, month range)
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})\b", name)
    if m:
        y, m1, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= m1 <= 12 and 1 <= m2 <= 12:
            return iso(y, m1), iso(y, m2)

    # YYYY-M  (single anchor month)
    m = re.match(r"^(\d{4})-(\d{1,2})\b", name)
    if m:
        y, m1 = int(m.group(1)), int(m.group(2))
        if 1 <= m1 <= 12:
            return iso(y, m1), None

    return None, None


def add_weeks(iso_date: Optional[str], weeks: int) -> Optional[str]:
    """Add N weeks to an ISO date string; used to anchor week/day-labelled logs."""
    if not iso_date:
        return None
    try:
        d = datetime.fromisoformat(iso_date)
    except ValueError:
        return None
    return (d + timedelta(weeks=weeks)).date().isoformat()
