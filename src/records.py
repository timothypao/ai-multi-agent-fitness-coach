"""Normalised record types every parser emits.

Parsers never touch SQL. They return an object graph of these dataclasses and
``db.load_sessions`` / ``db.load_daily_metrics`` / ``db.load_nutrition`` handle
insertion, program/block de-duplication, and foreign-key wiring.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ProgramRec:
    name: str
    source_file: Optional[str] = None
    program_type: Optional[str] = None
    coach: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    notes: Optional[str] = None


@dataclass
class BlockRec:
    name: Optional[str] = None
    block_index: Optional[int] = None
    week_offset: Optional[int] = None
    focus: Optional[str] = None
    notes: Optional[str] = None


@dataclass
class StrengthSetRec:
    set_index: int
    exercise_raw: str
    reps: Optional[float] = None
    weight_orig: Optional[float] = None
    unit_orig: Optional[str] = None
    weight_kg: Optional[float] = None
    rpe: Optional[float] = None
    is_planned: bool = False
    is_inferred_set: bool = False
    raw_value: Optional[str] = None
    notes: Optional[str] = None


@dataclass
class CardioDetailRec:
    distance_m: Optional[float] = None
    distance_orig: Optional[float] = None
    unit_orig: Optional[str] = None
    moving_time_s: Optional[int] = None
    elapsed_time_s: Optional[int] = None
    avg_pace_s_per_km: Optional[float] = None
    avg_speed_ms: Optional[float] = None
    elevation_gain_m: Optional[float] = None
    elevation_loss_m: Optional[float] = None
    avg_cadence: Optional[float] = None
    avg_watts: Optional[float] = None
    gear: Optional[str] = None
    raw_value: Optional[str] = None


@dataclass
class NoteRec:
    text: str
    entity_type: str = "session"        # session | set | program | block | nutrition
    author: Optional[str] = None
    date: Optional[str] = None
    source_file: Optional[str] = None
    source: Optional[str] = None


@dataclass
class SessionRec:
    date: Optional[str]
    source: str
    source_id: str
    date_precision: str = "exact"
    activity_type: Optional[str] = None
    name: Optional[str] = None
    source_file: Optional[str] = None
    source_layout: Optional[str] = None
    is_planned: bool = False
    duration_s: Optional[int] = None
    calories: Optional[float] = None
    relative_effort: Optional[float] = None
    avg_hr: Optional[float] = None
    max_hr: Optional[float] = None
    total_sets: Optional[float] = None
    total_reps: Optional[float] = None
    total_weight_kg: Optional[float] = None
    notes: Optional[str] = None
    # Optional relations
    program: Optional[ProgramRec] = None
    block: Optional[BlockRec] = None
    strength_sets: List[StrengthSetRec] = field(default_factory=list)
    cardio: Optional[CardioDetailRec] = None
    note_recs: List[NoteRec] = field(default_factory=list)


@dataclass
class DailyMetricRec:
    date: str
    source: str
    source_file: Optional[str] = None
    bodyweight_kg: Optional[float] = None
    bodyweight_orig: Optional[float] = None
    bodyweight_unit: Optional[str] = None
    body_fat_pct: Optional[float] = None
    sleep_score: Optional[float] = None
    sleep_duration_s: Optional[int] = None
    resting_hr: Optional[float] = None
    hrv_ms: Optional[float] = None
    stress_avg: Optional[float] = None
    body_battery_high: Optional[float] = None
    body_battery_low: Optional[float] = None
    vo2max: Optional[float] = None
    training_readiness: Optional[float] = None
    steps: Optional[int] = None
    raw_value: Optional[str] = None


@dataclass
class NutritionEntryRec:
    date: str
    meal: Optional[str] = None
    source: str = "mfp"
    source_file: Optional[str] = None
    calories: Optional[float] = None
    fat_g: Optional[float] = None
    sat_fat_g: Optional[float] = None
    poly_fat_g: Optional[float] = None
    mono_fat_g: Optional[float] = None
    trans_fat_g: Optional[float] = None
    cholesterol_mg: Optional[float] = None
    sodium_mg: Optional[float] = None
    potassium_mg: Optional[float] = None
    carbs_g: Optional[float] = None
    fiber_g: Optional[float] = None
    sugar_g: Optional[float] = None
    protein_g: Optional[float] = None
    vitamin_a: Optional[float] = None
    vitamin_c: Optional[float] = None
    calcium: Optional[float] = None
    iron: Optional[float] = None
    note: Optional[str] = None
    raw_value: Optional[str] = None
