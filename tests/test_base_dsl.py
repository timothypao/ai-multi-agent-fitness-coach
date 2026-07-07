"""Token -> expected-rows tests for the cell-DSL parser.

These are the primary guard against silent misparsing: a wrong decode produces
plausible-but-wrong rows that row-count asserts can't catch. Every case here is
drawn from a real cell observed in the training logs.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.parsers import base  # noqa: E402


# ── parse_percent / parse_rpe ─────────────────────────────────────────────────
def test_percent():
    assert base.parse_percent("4 x 8 @ 65%") == 65.0
    assert base.parse_percent("72.5%") == 72.5
    assert base.parse_percent("no percent here") is None


def test_rpe_simple():
    assert base.parse_rpe("RPE 8.0") == 8.0
    assert base.parse_rpe("@6") == 6.0
    assert base.parse_rpe("3 x 15 @ RPE 9") == 9.0


def test_rpe_range_midpoint():
    assert base.parse_rpe("@4-5") == 4.5


def test_rpe_ignores_intensity_percent():
    # '@ 65%' is an intensity, not an RPE — must not degrade to 6 or return 65.
    assert base.parse_rpe("4 x 8 @ 65%") is None


def test_rpe_percent_then_rpe():
    # '65%+ @ RPE 8' -> the RPE is 8, not 65.
    assert base.parse_rpe("65%+ @ RPE 8") == 8.0


# ── parse_number_list ─────────────────────────────────────────────────────────
def test_number_list_commas():
    assert base.parse_number_list("100,150,150,120") == [100, 150, 150, 120]
    assert base.parse_number_list("70, 60, 50, 50") == [70, 60, 50, 50]


def test_number_list_cluster_plus():
    assert base.parse_number_list("10+10+5") == [10, 10, 5]


# ── weight tokens ─────────────────────────────────────────────────────────────
def test_weight_bodyweight():
    w = base.parse_weight_token("BW")
    assert w.unit == "bw" and w.value is None


def test_weight_lb_kg_pair_takes_lb():
    w = base.parse_weight_token("200/90")
    assert w.value == 200.0 and w.unit == "lb"


def test_weight_per_side_dumbbell():
    w = base.parse_weight_token("60(x2)")
    assert w.value == 60.0 and w.per_side is True


def test_weight_plates_not_convertible():
    w = base.parse_weight_token("2 plates")
    assert w.unit == "plates"


def test_weight_plain_number_default_unit():
    w = base.parse_weight_token("100")
    assert w.value == 100.0 and w.unit == "lb"


# ── combined weight+reps (Candito) ────────────────────────────────────────────
def test_weight_reps_combined():
    weight, reps, note = base.parse_weight_reps("100 x6 (4)")
    assert weight == 100.0 and reps == 6.0 and note == "4"


# ── set schemes ───────────────────────────────────────────────────────────────
def test_scheme_basic():
    s = base.parse_set_scheme("4 x 8 @ 65%")
    assert s.sets == 4 and s.reps == 8 and s.intensity_pct == 65.0 and s.rpe is None


def test_scheme_rep_range_midpoint():
    s = base.parse_set_scheme("3 x 12-15")
    assert s.sets == 3 and s.reps_low == 12 and s.reps_high == 15 and s.reps == 13.5


def test_scheme_mikey_code_ignored():
    s = base.parse_set_scheme("3x5 T3")
    assert s.sets == 3 and s.reps == 5 and s.rpe is None


def test_scheme_with_rpe():
    s = base.parse_set_scheme("3 x 15 @ RPE 9")
    assert s.sets == 3 and s.reps == 15 and s.rpe == 9.0


# ── explode vs explicit builders ──────────────────────────────────────────────
def test_expand_scheme_explodes_to_n_rows():
    s = base.parse_set_scheme("4 x 8 @ 65%")
    rows = base.expand_scheme("Comp Squat", s, weight=140, unit="lb", is_planned=True)
    assert len(rows) == 4
    assert [r.set_index for r in rows] == [1, 2, 3, 4]
    assert all(r.reps == 8 for r in rows)
    assert all(r.is_inferred_set for r in rows)      # inferred from shorthand
    assert all(r.is_planned for r in rows)
    # 140 lb -> ~63.5 kg
    assert rows[0].weight_kg == round(140 / units_lb_per_kg(), 4)


def test_expand_single_set_not_inferred():
    s = base.parse_set_scheme("1 x 2 @ 75%")
    rows = base.expand_scheme("Comp Squat", s, weight=160)
    assert len(rows) == 1 and rows[0].is_inferred_set is False


def test_build_sets_from_lists_per_set():
    # '10,7,7,7' reps @ '100,150,150,120' lb -> 4 explicit sets, not inferred.
    reps = base.parse_number_list("10,7,7,7")
    weights = base.parse_number_list("100,150,150,120")
    rows = base.build_sets_from_lists("Smith HB", reps_list=reps, weight_list=weights)
    assert len(rows) == 4
    assert [r.reps for r in rows] == [10, 7, 7, 7]
    assert [r.weight_orig for r in rows] == [100, 150, 150, 120]
    assert all(not r.is_inferred_set for r in rows)


def test_build_sets_broadcast_single_weight():
    # one weight, three rep entries -> weight broadcasts across all sets
    rows = base.build_sets_from_lists(
        "Chin Ups", reps_list=[8, 8, 8], weight_list=[45]
    )
    assert len(rows) == 3
    assert all(r.weight_orig == 45 for r in rows)


def units_lb_per_kg():
    from src import units

    return units.LB_PER_KG
