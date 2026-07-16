"""Validate the is_stalled thresholds against the athlete's REAL lifts.

Run:  python -m src.mcp_server.validate_stall

For each main lift, replay stall_analysis at every session date (rolling as_of)
and report: how much of the timeline is flagged stalled, and — the point of the
exercise — any FALSE POSITIVE where a lift is called stalled at or right before a
new all-time-high e1RM. If those show up, the window/threshold in progression.py
is wrong and must be tuned before the agent is allowed to trust the flag.
"""
from __future__ import annotations

from datetime import date, timedelta

from .. import db
from . import progression, queries

MAIN_LIFTS = ["squat", "bench", "deadlift"]
FUTURE_PR_DAYS = 42  # a new PR this soon after a "stall" call => the stall was premature


def _d(s):
    return date.fromisoformat(s[:10])


def analyse_lift(conn, name: str) -> None:
    res = queries.get_progression(conn, name)
    series = res["series"]
    print(f"\n{'='*78}\n{name.upper()}  —  canonical={res['canonical_lift']}  "
          f"(matched {len(res['matched_exercise_names'])} raw names, "
          f"analysed {len(res['analysis_names'])}, excluded {len(res['excluded_variants'])}), "
          f"{len(series)} clean top-set points")
    if len(series) < progression.MIN_RECENT_SESSIONS + 1:
        print("  too few points to judge.")
        return

    peak = max(series, key=lambda p: p["e1rm_kg"])
    print(f"  span {series[0]['date']} .. {series[-1]['date']}   "
          f"peak e1RM {peak['e1rm_kg']}kg on {peak['date']}")

    conclusive = stalled = 0
    false_pos = []
    running_max = 0.0
    for i, p in enumerate(series):
        as_of = _d(p["date"])
        sa = progression.stall_analysis(series, as_of=as_of)
        if sa["is_stalled"] is None:
            running_max = max(running_max, p["e1rm_kg"])
            continue
        conclusive += 1
        at_ath = p["e1rm_kg"] >= running_max and running_max > 0
        future = [q for q in series[i + 1:]
                  if _d(q["date"]) <= as_of + timedelta(days=FUTURE_PR_DAYS)]
        breaks_soon = any(
            q["e1rm_kg"] >= sa["best_e1rm_recent_kg"] + sa["threshold_kg"] for q in future)
        if sa["is_stalled"]:
            stalled += 1
            if at_ath or breaks_soon:
                false_pos.append((p["date"], p["e1rm_kg"], sa, at_ath, breaks_soon))
        running_max = max(running_max, p["e1rm_kg"])

    pct = 100.0 * stalled / conclusive if conclusive else 0.0
    print(f"  conclusive dates: {conclusive}   flagged stalled: {stalled} ({pct:.0f}%)")
    print("  rolling timeline (date | e1RM | recent-best | prior-best | Δkg/thr | stalled):")
    shown = 0
    for p in series:
        sa = progression.stall_analysis(series, as_of=_d(p["date"]))
        if sa["is_stalled"] is None:
            continue
        if shown % 4 == 0:
            print(f"    {p['date']} | {p['e1rm_kg']:6.1f} | "
                  f"{sa['best_e1rm_recent_kg']:6.1f} | {sa['best_e1rm_prior_kg']:6.1f} | "
                  f"{sa['delta_kg']:+5.1f}/{sa['threshold_kg']:.1f} | "
                  f"{'STALL' if sa['is_stalled'] else '   ok'}")
        shown += 1

    if false_pos:
        print(f"  ⚠ {len(false_pos)} POSSIBLE FALSE POSITIVE(S) "
              f"(stalled at all-time high, or a PR within {FUTURE_PR_DAYS}d):")
        for d, e, sa, ath, soon in false_pos[:8]:
            why = ", ".join(x for x, f in [("at-ATH", ath), ("PR-soon", soon)] if f)
            print(f"    {d}: e1RM {e}kg stalled ({why}); "
                  f"recent {sa['best_e1rm_recent_kg']} vs prior {sa['best_e1rm_prior_kg']}")
    else:
        print("  no false positives detected (no stall call at/just before an e1RM high).")


def main():
    conn = db.connect()
    print(f"Thresholds: window={progression.WINDOW_DAYS}d  abs={progression.ABS_THRESHOLD_KG}kg  "
          f"rel={progression.REL_THRESHOLD_PCT}%  min_recent={progression.MIN_RECENT_SESSIONS}  "
          f"rep_cap={progression.REP_CAP_FOR_TOP_SET}  floor={progression.MIN_PLAUSIBLE_TOP_KG}kg")
    for lift in MAIN_LIFTS:
        analyse_lift(conn, lift)
    conn.close()


if __name__ == "__main__":
    main()
