# NYC 311 Service Requests Data Warehouse

DuckDB + dbt ELT warehouse over NYC Open Data 311 requests: a Python loader appends Socrata batches to `raw.service_requests`; dbt builds staging, an enriched view, an incremental fact and three marts, with 26 dbt tests, lineage, CSVs and an offline dashboard.

![Dashboard preview](reports/dashboard.svg)

## Architecture

```
Socrata API: NYC 311 Service Requests (12 fields)
   | scripts/load_raw.py: retry fetch, save raw JSON, append batch
   v
DuckDB raw.service_requests (text + ingested_at + batch_id)
   | dbt source -> stg_service_requests (typed, cleaned, deduped per key)
   v
int_requests_enriched -> fct_service_requests (incremental, delete+insert on unique_key)
   +--> mart_daily_requests | mart_agency_performance | mart_complaint_types
   | export_marts.py, build_report.py, build_preview.py
   v
reports/*.csv, dashboard.html, dashboard.svg
```

Stack: Python 3.12, dbt Core 1.12.8, dbt-duckdb 1.12.0, DuckDB 2.0.1, pandas 3.1.2, pytest 9.2.0. Layout: `models/{staging,intermediate,marts}`, `tests/`, `scripts/`, `reports/`, `docs/`.

## How to run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
bash scripts/run_pipeline.sh
```

The script resets `data/warehouse.duckdb`, loads batch 1 (Jan 1-3, 2026), runs `dbt build`, loads batch 2 (Jan 2-4; overlaps Jan 2), runs `dbt build` twice, then docs generate, CSV/dashboard/lineage builds and `pytest`. Manual dbt: `DBT_PROFILES_DIR=. .venv/bin/dbt build --profiles-dir . --project-dir .`. Raw JSON stays in `data/raw/`; offline reload: `load_raw.py --input data/raw/311_<batch>.json --batch-id <batch>`. Loader retries 503/429/URL errors 4 times (one real 503 occurred).

## Measured results (2026-12-17 UTC)

| Step | Measured |
|---|---|
| Raw loads | Batch 1: 18,673 rows (7.0 MB); batch 2: 19,210 rows (7.2 MB); 37,883 raw rows; 10,381 keys in both batches |
| Fact | 27,502 unique requests, Jan 1-3 2026, 15 agencies, 137 complaint types; 26,929 Closed (97.92%); avg 205.05 h, median 20.5 h |
| dbt builds | 32/32 pass each: build 1 full refresh 0.84 s (18,673 rows); build 2 no-op 0.97 s (0 rows); build 3 incremental 1.07 s (19,210 rows in 0.20 s: 10,381 replaced, 8,829 added); build 4 no-op 1.00 s (0 rows) |
| Docs + tests | docs generate: 6 models, 1 source, 26 tests (manifest 735 KB); `pytest`: 3 passed in 0.42 s |

Daily volume: Jan 1 8,292 (98.12% closed), Jan 2 10,381 (97.70%), Jan 3 8,829 (97.98%).

- **Agencies:** NYPD 11,099 (100% closed, median 1.17 h); HPD 10,743 (99.11%, median 79.10 h, 43.42% within 72 h); DSNY 1,294; DOT 1,146; EDC 277 (0% closed); TLC median 2,396.70 h.
- **Complaints:** HEAT/HOT WATER 7,165 (26.05%, median 67.91 h); Illegal Parking 3,842 (median 1.46 h); Noise - Residential 3,304 (median 1.01 h); Noise - Helicopter 277 (0% closed).
- **Boroughs:** Brooklyn 8,180; Bronx 6,303; Queens 6,196; Manhattan 5,994 (95.06% closed); Staten Island 808.
- **Data quality:** 2 raw rows had `closed_date` before `created_date` (nulled in staging); 288 requests (1.05%) lack coordinates; 573 are not Closed.

Details: [docs/RESULTS.md](docs/RESULTS.md), [docs/MARTS.md](docs/MARTS.md), [docs/lineage.md](docs/lineage.md); dashboard [reports/dashboard.html](reports/dashboard.html); CSVs in `reports/`.

## Tests and limits

`dbt build`: 32/32 = 6 models + 24 schema tests + 2 singular tests (`assert_mart_totals_match_fct`, `assert_valid_timestamps`). `pytest`: 3 passed. Not verified: >3 days or the 1,025,744-row Q1 window, Socrata token/pagination, scheduler, cloud warehouse, concurrent writers, or `dbt docs serve` in a browser.

## Lessons and next steps

- Append-only raw + staging dedupe + `delete+insert` on `unique_key` made overlapping refetches safe: 10,381 keys collapsed to 27,502 requests.
- Real data had two close-before-create rows; staging fixes them and a singular test enforces the rule. A Socrata 503 showed why retries matter.
- Next: lookback window for late status changes, app-token pagination, scheduling, source freshness/exposures, Postgres/Snowflake port.

## How it works

1. `load_raw.py` queries Socrata for a date window, retries failures, saves raw JSON, and appends text rows with `ingested_at` and `batch_id` to `raw.service_requests`.
2. `stg_service_requests` reads the source, casts types, normalises boroughs, nulls invalid `closed_at`, computes `resolution_hours`, and keeps the newest row per `unique_key`.
3. `int_requests_enriched` adds `is_closed`, `has_valid_closed_at`, and `resolved_within_72h`.
4. `fct_service_requests` is incremental (`unique_key`, `delete+insert`) and selects rows with `ingested_at` above the target maximum; new batches add/replace keys, no-op runs process 0 rows.
5. The three marts aggregate the fact; `export_marts.py` writes CSVs, `build_report.py`/`build_preview.py` render HTML/SVG, and `build_lineage.py` writes `docs/lineage.md`.
