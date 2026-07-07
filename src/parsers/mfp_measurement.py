"""MyFitnessPal ``Measurement-Summary`` -> daily_metrics bodyweight rows.

The file is just ``Date,Weight`` (weight in pounds, manually entered). Each row
becomes a daily_metrics row with source='mfp'. MFP is the upstream bodyweight
source (Garmin syncs from it) — reconciliation across sources happens in the
``v_bodyweight`` view, so this parser just records MFP's values verbatim + kg.
"""
from __future__ import annotations

import math
from typing import List, Optional

import pandas as pd

from .. import paths, units
from ..records import DailyMetricRec


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def parse(csv_path=None) -> List[DailyMetricRec]:
    csv_path = csv_path or paths.MFP_MEASUREMENT_CSV
    df = pd.read_csv(csv_path)
    source_file = str(getattr(csv_path, "name", csv_path))

    rows: List[DailyMetricRec] = []
    for _, r in df.iterrows():
        date = str(r.get("Date")).strip()
        weight_lb = _num(r.get("Weight"))
        if not date or weight_lb is None:
            continue
        rows.append(
            DailyMetricRec(
                date=date,
                source="mfp",
                source_file=source_file,
                bodyweight_kg=units.lb_to_kg(weight_lb),
                bodyweight_orig=weight_lb,
                bodyweight_unit="lb",
                raw_value=f"{weight_lb} lb",
            )
        )
    return rows
