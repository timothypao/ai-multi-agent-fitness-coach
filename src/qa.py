"""Data-quality / coverage report for the canonical store.

Run with:  python -m src.qa

Never auto-resolves anything — every check here surfaces information for
manual review (per the plan's "never destructive" rule). Exit code stays 0;
this is a report, not a gate.
"""
from __future__ import annotations

from . import db, paths


def _rows(conn, sql, params=()):
    return conn.execute(sql, params).fetchall()


def _section(title: str) -> None:
    print(f"\n=== {title} ===")


def coverage(conn) -> None:
    _section("Session coverage")
    total = _rows(conn, "SELECT COUNT(*) c FROM session")[0]["c"]
    print(f"total sessions: {total}")
    for r in _rows(conn, "SELECT source, COUNT(*) n, MIN(date) lo, MAX(date) hi FROM session GROUP BY source ORDER BY source"):
        print(f"  {r['source']:10} {r['n']:5}  {r['lo']} .. {r['hi']}")
    print("by activity_type:")
    for r in _rows(conn, "SELECT activity_type, COUNT(*) n FROM session GROUP BY activity_type ORDER BY n DESC"):
        print(f"  {str(r['activity_type']):18} {r['n']}")
    print("by year:")
    for r in _rows(conn, "SELECT substr(date,1,4) yr, COUNT(*) n FROM session WHERE date IS NOT NULL GROUP BY yr ORDER BY yr"):
        print(f"  {r['yr']}: {r['n']}")


def fidelity_spot_check(conn) -> None:
    _section("Fidelity spot-check (sample rows per layout)")
    # Tabular layouts (1 sample each); DSL-heavy layouts get more (3,4,6 = 5-10
    # per the plan — this is a smaller CI-friendly sample; scale up ad hoc).
    weighted = {"juggernaut": 5, "mikey_pyon": 5, "prs": 5}
    for r in _rows(conn, "SELECT DISTINCT source_layout FROM session ORDER BY source_layout"):
        layout = r["source_layout"]
        n = weighted.get(layout, 1)
        rows = _rows(
            conn,
            "SELECT id, date, date_precision, name, source_file FROM session "
            "WHERE source_layout = ? ORDER BY RANDOM() LIMIT ?",
            (layout, n),
        )
        print(f"  [{layout}] {len(rows)} sampled:")
        for s in rows:
            nsets = _rows(conn, "SELECT COUNT(*) c FROM strength_set WHERE session_id=?", (s["id"],))[0]["c"]
            print(f"      id={s['id']:5} {s['date']} ({s['date_precision']}) sets={nsets:3}  {s['name']!r}  <- {s['source_file']}")


def week_precision_report(conn) -> None:
    _section("Week-precision report (strength_set)")
    rows = _rows(
        conn,
        """
        SELECT
          CASE WHEN s.date < '2023-03-11' THEN 'pre-2023 (pre-Strava)' ELSE '2023+' END AS era,
          s.date_precision,
          COUNT(*) n
        FROM strength_set st JOIN session s ON s.id = st.session_id
        WHERE s.date IS NOT NULL
        GROUP BY era, s.date_precision
        ORDER BY era, s.date_precision
        """,
    )
    totals = {}
    for r in rows:
        totals.setdefault(r["era"], 0)
        totals[r["era"]] += r["n"]
    for r in rows:
        pct = 100.0 * r["n"] / totals[r["era"]]
        print(f"  {r['era']:24} {r['date_precision']:6} {r['n']:5}  ({pct:.1f}%)")


def null_and_flag_report(conn) -> None:
    _section("Null-rate + flag counts (strength_set)")
    total = _rows(conn, "SELECT COUNT(*) c FROM strength_set")[0]["c"]
    print(f"total strength_set rows: {total}")
    for col in ("reps", "weight_orig", "weight_kg", "rpe"):
        nulls = _rows(conn, f"SELECT COUNT(*) c FROM strength_set WHERE {col} IS NULL")[0]["c"]
        print(f"  NULL {col:14}: {nulls:5} ({100*nulls/total:.1f}%)")
    for flag in ("is_planned", "is_inferred_set"):
        n = _rows(conn, f"SELECT COUNT(*) c FROM strength_set WHERE {flag}=1")[0]["c"]
        print(f"  {flag:16} = 1: {n} ({100*n/total:.1f}%)")
    print("units_orig distribution:")
    for r in _rows(conn, "SELECT unit_orig, COUNT(*) n FROM strength_set GROUP BY unit_orig ORDER BY n DESC"):
        print(f"    {str(r['unit_orig']):10} {r['n']}")


def crosswalk_report(conn) -> None:
    _section("Crosswalk match rate")
    total_links = _rows(conn, "SELECT COUNT(*) c FROM session_link")[0]["c"]
    print(f"total session_link rows: {total_links}")
    for r in _rows(conn, "SELECT match_type, COUNT(*) n, AVG(confidence) avg_conf FROM session_link GROUP BY match_type"):
        print(f"  {r['match_type']:16} {r['n']:5}  avg_confidence={r['avg_conf']:.2f}")

    # % of 2023+ Sheets sessions linked to a Strava activity.
    sheets_2023 = _rows(
        conn, "SELECT COUNT(*) c FROM session WHERE source='sheets' AND date >= '2023-01-01'"
    )[0]["c"]
    linked_2023 = _rows(
        conn,
        """
        SELECT COUNT(DISTINCT sl.session_a) c FROM session_link sl
        JOIN session s ON s.id = sl.session_a
        WHERE sl.match_type='strava_sheets' AND s.date >= '2023-01-01'
        """,
    )[0]["c"]
    if sheets_2023:
        print(f"2023+ sheets sessions linked to Strava: {linked_2023}/{sheets_2023} ({100*linked_2023/sheets_2023:.1f}%)")


def mfp_completeness_report(conn) -> None:
    _section("MFP nutrition completeness")
    total_days = _rows(conn, "SELECT COUNT(*) c FROM v_nutrition_daily")[0]["c"]
    complete = _rows(conn, "SELECT COUNT(*) c FROM v_nutrition_daily WHERE is_complete=1")[0]["c"]
    print(f"logged days: {total_days}, complete: {complete} ({100*complete/total_days:.1f}%)" if total_days else "no nutrition data")
    print("logged_meal_count distribution:")
    for r in _rows(conn, "SELECT logged_meal_count, COUNT(*) n FROM v_nutrition_daily GROUP BY logged_meal_count ORDER BY logged_meal_count"):
        print(f"  {r['logged_meal_count']} meals: {r['n']} days")
    print("plausibility flags (kcal outside 500-6000):")
    bad = _rows(conn, "SELECT date, calories FROM v_nutrition_daily WHERE calories < 500 OR calories > 6000 ORDER BY date")
    print(f"  {len(bad)} flagged days" + (f" (e.g. {bad[0]['date']}: {bad[0]['calories']:.0f} kcal)" if bad else ""))


def bodyweight_reconciliation_report(conn) -> None:
    _section("Bodyweight cross-source reconciliation")
    for r in _rows(conn, "SELECT source, COUNT(*) n, MIN(date) lo, MAX(date) hi FROM daily_metrics WHERE bodyweight_kg IS NOT NULL GROUP BY source"):
        print(f"  {r['source']:10} {r['n']:5} days  {r['lo']} .. {r['hi']}")
    multi = _rows(
        conn,
        "SELECT COUNT(*) c FROM v_bodyweight WHERE sources_present LIKE '%,%'",
    )[0]["c"]
    print(f"dates with >=2 sources: {multi}")
    if multi:
        big = _rows(
            conn,
            "SELECT date, bw_mfp, bw_garmin, bw_sheets, max_source_delta_kg FROM v_bodyweight "
            "WHERE sources_present LIKE '%,%' ORDER BY max_source_delta_kg DESC LIMIT 5",
        )
        print("  largest disagreements:")
        for r in big:
            print(f"    {r['date']}: mfp={r['bw_mfp']} garmin={r['bw_garmin']} sheets={r['bw_sheets']}  delta={r['max_source_delta_kg']:.2f}kg")


def garmin_report(conn) -> None:
    _section("Garmin coverage (pending export)")
    n = _rows(conn, "SELECT COUNT(*) c FROM session WHERE source='garmin'")[0]["c"]
    if n == 0:
        print("  no Garmin data ingested yet — export not yet present (see CLAUDE.md roadmap)")
        return
    print(f"  {n} Garmin sessions")
    linked = _rows(conn, "SELECT COUNT(*) c FROM session_link WHERE match_type='garmin_strava'")[0]["c"]
    print(f"  linked to Strava: {linked} ({100*linked/n:.1f}%)" if n else "")


def sanity_queries(conn) -> None:
    _section("SQL sanity queries")
    print("Squat top-set weight over time (last 5 logged, any 'squat' exercise):")
    for r in _rows(
        conn,
        "SELECT s.date, st.exercise_raw, st.weight_kg FROM strength_set st JOIN session s ON s.id=st.session_id "
        "WHERE lower(st.exercise_raw) LIKE '%squat%' AND st.weight_kg IS NOT NULL AND st.is_planned=0 "
        "ORDER BY s.date DESC LIMIT 5",
    ):
        print(f"  {r['date']}  {r['exercise_raw']:20} {r['weight_kg']:.1f} kg")

    print("Weekly running mileage (last 5 weeks with data):")
    for r in _rows(
        conn,
        """
        SELECT strftime('%Y-%W', s.date) wk, SUM(c.distance_m)/1000.0 km
        FROM session s JOIN cardio_detail c ON c.session_id=s.id
        WHERE s.activity_type='run' AND s.date IS NOT NULL
        GROUP BY wk ORDER BY wk DESC LIMIT 5
        """,
    ):
        print(f"  {r['wk']}: {r['km']:.1f} km")

    print("'Told vs did' — a Juggernaut squat day (planned vs. actual):")
    for r in _rows(
        conn,
        """
        SELECT s.date, a.set_index, a.reps AS planned_reps, b.reps AS actual_reps,
               a.weight_kg AS planned_kg, b.weight_kg AS actual_kg
        FROM strength_set a
        JOIN strength_set b ON a.session_id=b.session_id AND a.exercise_raw=b.exercise_raw
             AND a.set_index=b.set_index AND a.is_planned=1 AND b.is_planned=0
        JOIN session s ON s.id=a.session_id
        WHERE s.source_layout='juggernaut'
        ORDER BY s.date LIMIT 3
        """,
    ):
        print(f"  {r['date']} set{r['set_index']}: planned {r['planned_reps']}@{r['planned_kg']:.1f}kg "
              f"vs actual {r['actual_reps']}@{r['actual_kg']:.1f}kg")


def main() -> None:
    conn = db.connect()
    coverage(conn)
    fidelity_spot_check(conn)
    week_precision_report(conn)
    null_and_flag_report(conn)
    crosswalk_report(conn)
    mfp_completeness_report(conn)
    bodyweight_reconciliation_report(conn)
    garmin_report(conn)
    sanity_queries(conn)
    conn.close()


if __name__ == "__main__":
    main()
