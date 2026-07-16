# AI Multi-Agent Fitness Coach: Data Consolidation

A multi-agent, MCP-orchestrated fitness coach whose recommendations are grounded in ~7 years of one athlete's real lifting and running history. **Phase 1** (data consolidation) turned that scattered history into one canonical SQLite store: a Strava export, 18 hand-built Google Sheets training logs (2019–2025, across seven distinct layouts), a MyFitnessPal export, and a pending Garmin export. **Phase 2** (current) builds a single grounded coaching agent over that store: a small MCP tool layer that reads `canonical.db`, plus a hand-written agent loop that answers "what should my next training block be?" with a structured recommendation citing the exact tool results that justify it.

## Four sources, three grains

| Source | What it is | Grain | Table(s) |
|---|---|---|---|
| **Strava** | 714 activities, 2023–2026, sensor-derived (HR, GPS, power, pace) | session | `session` + `cardio_detail` |
| **Google Sheets logs** | 18 spreadsheets, 2019–2025, across 7 layouts (Candito, Juggernaut, free-form diary, coded shorthand, others); the only source with per-set prescribed-vs-performed detail | session | `session` + `strength_set` |
| **MyFitnessPal** | Nutrition log + daily bodyweight, 2020–2026 | meal / daily | `nutrition_entry`, `daily_metrics` |
| **Garmin** *(designed, not yet ingested)* | Activities + wellness (sleep, HRV, resting HR, VO2max) | session / daily | `session`, `daily_metrics` |

The sources disagree on resolution, so the schema keeps three grains instead of forcing one. A lift is a set, a wellness metric is a day, a food entry is a meal (MyFitnessPal's export has no per-food detail). Collapsing them would either destroy the per-set progression signal the eval needs or invent a precision the data doesn't have.

## Non-destructive by design

Two sources often describe the same training day: a Strava run with sensor data, and the sheet that prescribed it. Merging them into one row is the obvious move, and the schema deliberately avoids it.

Every row carries full provenance (`source`, `source_id`, `source_file`, `source_layout`), so any number traces back to the exact cell it came from. Overlapping sessions are soft-linked through `session_link` (with a match type and confidence) while both rows persist untouched. The sheet's prescription and Strava's sensor truth are different real facts about the same day, and the eval needs to compare them rather than average them.

Planned vs. performed is a row discriminator (`is_planned`), not dual columns. A prescription and its outcome can have different set counts (4 sets prescribed, an AMRAP top set logged), so `*_planned`/`*_actual` columns would be NULL-heavy or unable to represent the mismatch. One row per set per phase keeps it uniform across every layout, and "told vs. did" falls out of a self-join:

```sql
SELECT a.reps AS planned_reps, b.reps AS actual_reps
FROM strength_set a
JOIN strength_set b
  ON a.session_id = b.session_id AND a.exercise_raw = b.exercise_raw
 AND a.set_index = b.set_index AND a.is_planned = 1 AND b.is_planned = 0;
```

Bodyweight gets the same treatment. `daily_metrics` keeps one row per `(date, source)`, and the `v_bodyweight` view picks a preferred value (MyFitnessPal is the manually-entered upstream; Garmin syncs from it) while surfacing every source and the spread between them. Rollups like `v_nutrition_daily` are views computed at read time, never baked aggregates, and they flag incomplete logging days rather than under-reporting them.

## Data integrity

The biggest risk here isn't missing data. It's data that looks correct but isn't. Seven spreadsheet layouts, several with corruption baked in by Excel's auto-formatting, made that a recurring failure mode. Three classes of bug turned up by diffing parsed output against the raw cells, the kind of check that row-count validation lets through silently.

**Corrupted dates leaking into numeric fields.** Excel auto-formats an ambiguous typed value (`3/10` meant as a pain score, `6-7-7` meant as rep counts) into a date cell, destroying the original. Afterward the cell only stringifies to something like `2022-03-10 00:00:00`. A naive "first number in the string" regex then pulls the year out as a plausible-looking weight or rep count that has no relationship to anything logged. This one was found and fixed three separate times across different parsers before being centralized into a single guard (`base.is_corrupted_date_text`) that every scalar extraction now routes through.

**Reference-sheet contamination.** Most layouts include a sheet that isn't training data: a 1RM calculator, an athlete profile, an RPE chart. One competition-prep percentage table had no skip logic and got ingested as real sessions, turning training-max weights into fake exercise names (`exercise_raw='208.33'`). The fix is a two-layer guard: a known-name list, plus a content fallback (no `Day N`/`Week N`/weekday markers anywhere means it isn't training data) that catches the next unnamed calculator tab automatically.

**The `standard_block` layout, the most severe finding.** This is the dominant modern format (8 of 18 files), so its bugs had the widest blast radius.

- *332 fabricated weights.* Per-set weights were sometimes concatenated with no separator (`'315225225'` for three sets), producing a single 300-million-pound "weight." Recovered by splitting into plausible chunks where the digits divide evenly. Where they can't (`[90,110]` vs `[9,0,110]` is undecidable by digits alone), the value is flagged implausible rather than guessed.
- *Two files misread their own columns.* An inserted training-partner column and a pain-scale column each shifted everything after them by one, so `@RPE` was read as a note and the real notes column was never read at all. For one file that was 80 rows of clinically relevant rehab text like *"Raw - right side goes hurt again after 3rd set"*. Fixed by detecting column roles from each section's header row instead of assuming a fixed offset.
- *RPE was 0% captured across all 8 files* (8,393 sets), a gap the column-role fix exposed. The `@RPE` column holds bare numbers, but the shared RPE parser requires an `@8`/`RPE 8` prefix elsewhere to avoid misreading stray numbers. A column-specific fallback brought capture to 50–91% per file (the rest genuinely unlogged).

When a value is ambiguous or unrecoverable, it's stored as `NULL` with the original cell kept verbatim in `raw_value`, never a guess and never a silent drop. A plausible wrong number is worse than a visible gap, because the gap gets noticed.

## Known limitations

- **Pre-2023 lifting is mostly week-precision.** Week/day-labeled sheets carry no per-entry dates, so they're anchored approximately and upgraded to exact only on a Strava match. Strava starts 2023-03, so 68% of pre-2023 strength sets stay at week precision, versus 44% for 2023+ sets (373 sessions were upgraded via crosswalk). This bounds how finely a time-sliced eval can compare pre-2023 outcomes.
- **The PRs layout (one 2021 file) has thin coverage.** 78 sessions and 1,248 sets from an unusual dual-table structure, verified against raw cell density but less scrutinized than the other six.
- **Garmin is designed, not ingested.** Parsers and a Garmin-to-Strava crosswalk are specced (a >90% link rate is expected, since Strava syncs from Garmin) but not yet built.
- **Exercise names are raw, not canonicalized.** `exercise_map` is intentionally an empty table. Mapping `"Comp Squat"`, `"LB Sq"`, and `"Low Bar Squat"` to one identity is a separate judgment-heavy pass, not an ingestion-time guess.
- **27 `standard_block` weights remain unrecoverable**, all flagged implausible in `notes` rather than silently trusted.

## Schema

![schema diagram](docs/schema.svg)

## Setup

Requires **Python 3.10+** (the `mcp` SDK's floor). If your system Python is older, [`uv`](https://docs.astral.sh/uv/) can install and manage one without touching system Python: `uv python install 3.12 && uv venv --python 3.12 .venv`.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"     # pandas, openpyxl, anthropic, mcp, pytest

python -m pytest tests/           # DSL parser tests + Phase 2 unit/regression tests
python -m src.ingest              # rebuild data/canonical.db from scratch (idempotent)
python -m src.qa                  # coverage, fidelity spot-checks, crosswalk rate
python -m src.mcp_server.validate_stall   # sanity-check is_stalled against real lift history
```

`src/ingest.py` drops and recreates every table on each run (including the `exercise_map` canonicalization seed for the big-3 barbell lifts), so every build is clean. Raw exports are read in place from their export folders at the project root and are gitignored along with `data/*.db`. This is personal health data and none of it is committed — the same applies to `traces/`, which the agent writes per-run logs to.

### Phase 2: running the coaching agent

Needs Anthropic credentials on the environment (`ANTHROPIC_API_KEY`, or an `ant auth login` profile):

```bash
python -m src.mcp_server.server   # run the MCP tool server standalone (stdio), e.g. for `mcp dev` or Claude Desktop
python -m src.agent.run "What should my next training block be?"
python -m src.agent.run "What should my next block be if I'm prioritizing running?"
```

Prints a validated, grounded JSON recommendation to stdout and writes a full step-by-step trace to `traces/<timestamp>.jsonl`.
