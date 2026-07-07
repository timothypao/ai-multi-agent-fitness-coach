"""MyFitnessPal ``Nutrition-Summary`` -> nutrition_entry (meal grain).

The export is aggregated to one row per (Date, Meal) — there are NO per-food
rows, so ``food_raw`` is intentionally absent (the atomic grain is the meal).
Daily totals + the logging-completeness flag are derived downstream in the
``v_nutrition_daily`` view, never baked here.
"""
from __future__ import annotations

import math
from typing import List, Optional

import pandas as pd

from .. import paths
from ..records import NutritionEntryRec

# CSV header -> record field.
_COLS = {
    "Calories": "calories",
    "Fat (g)": "fat_g",
    "Saturated Fat": "sat_fat_g",
    "Polyunsaturated Fat": "poly_fat_g",
    "Monounsaturated Fat": "mono_fat_g",
    "Trans Fat": "trans_fat_g",
    "Cholesterol": "cholesterol_mg",
    "Sodium (mg)": "sodium_mg",
    "Potassium": "potassium_mg",
    "Carbohydrates (g)": "carbs_g",
    "Fiber": "fiber_g",
    "Sugar": "sugar_g",
    "Protein (g)": "protein_g",
    "Vitamin A": "vitamin_a",
    "Vitamin C": "vitamin_c",
    "Calcium": "calcium",
    "Iron": "iron",
}


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _str(v) -> Optional[str]:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    s = str(v).strip()
    return s or None


def parse(csv_path=None) -> List[NutritionEntryRec]:
    csv_path = csv_path or paths.MFP_NUTRITION_CSV
    df = pd.read_csv(csv_path)
    source_file = str(getattr(csv_path, "name", csv_path))

    rows: List[NutritionEntryRec] = []
    for _, r in df.iterrows():
        date = _str(r.get("Date"))
        if not date:
            continue
        rec = NutritionEntryRec(
            date=date,
            meal=_str(r.get("Meal")),
            source="mfp",
            source_file=source_file,
            note=_str(r.get("Note")),
            raw_value=None,
        )
        for csv_col, field in _COLS.items():
            setattr(rec, field, _num(r.get(csv_col)))
        rows.append(rec)
    return rows
