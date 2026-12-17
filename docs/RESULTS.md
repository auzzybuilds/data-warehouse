# Run results - NYC 311 Data Warehouse

Measured on 2026-12-17 UTC on Linux (2 vCPU, 3.8 GB RAM): Python 3.12, dbt Core 1.12.8, dbt-duckdb 1.12.0, DuckDB 2.0.1, pandas 3.1.2, pytest 9.2.0. Source: NYC Open Data Socrata endpoint `https://data.cityofnewyork.us/resource/erm2-nwe9.json` (311 Service Requests), 12 selected fields. Raw JSON and `data/warehouse.duckdb` are gitignored. Full mart tables are in [MARTS.md](MARTS.md); generated lineage is in [lineage.md](lineage.md).

Raw loads now record full-precision `ingested_at`, `batch_id` and a monotonic `batch_seq`; `raw.load_batches` stores one row per load. Staging picks the newest `batch_seq` per `unique_key` and the incremental fact model filters on `batch_seq > max(batch_seq)`, so two batches loaded within the same second cannot be lost. `scripts/run_pipeline.sh` is non-destructive by default and adds `--fresh` and `--offline` flags.

## Raw loads and incremental builds

| Step | Result |
|---|---|
| Batch 1 (`--start 2026-01-01 --end 2026-01-03`, id `20260101_0103`) | 18,673 rows fetched, 7.0 MB JSON, appended to `raw.service_requests` |
| dbt build 1 (full refresh) | 32/32 pass in 0.84 s; `fct_service_requests` created with 18,673 rows in 0.13 s; marts: 12 daily, 15 agency, 20 complaint rows |
| dbt build 2 (no new raw) | 32/32 pass in 0.97 s; `fct_service_requests` processed 0 rows in 0.14 s |
| Batch 2 (`--start 2026-01-02 --end 2026-01-04`, id `20260102_0104`) | 19,210 rows fetched, 7.2 MB JSON, appended; 2 overlapping days with batch 1 create 10,381 duplicate `unique_key` rows in raw |
| dbt build 3 (after batch 2) | 32/32 pass in 1.07 s; incremental `fct_service_requests` processed 19,210 rows in 0.20 s (delete+insert: 10,381 keys replaced, 8,829 added); marts rebuilt: 18 daily, 15 agency, 20 complaint rows |
| dbt build 4 (no new raw) | 32/32 pass in 1.00 s; `fct_service_requests` processed 0 rows in 0.15 s |
| `dbt docs generate` | Manifest 735 KB and catalog 12 KB written; 6 models, 26 data tests, 1 source, 530 macros |
| `pytest -q` | 10 passed in 13.77 s after the `batch_seq` fix (loader unit tests + dbt build on a deterministic fixture) |

Warehouse after build 4: 37,883 raw rows (`raw.load_batches`: seq 1 = 18,673 rows, seq 2 = 19,210 rows), 27,502 distinct keys in `fct_service_requests`, dates 2026-01-01 to 2026-01-03 (3 days), 15 agencies, 137 complaint types. The Socrata API returned one transient HTTP 503 during an earlier batch 2 load; the loader retries with backoff (4 attempts), and the retry succeeded. On 2026-12-17 UTC `bash scripts/run_pipeline.sh --fresh` was run end to end from a clean warehouse and exited 0: 18,673 + 19,210 rows loaded, three `dbt build` runs each PASS=32, docs/lineage/CSVs/HTML/SVG rebuilt, and 10 pytest tests passed. `bash scripts/run_pipeline.sh --offline` then exited 0, reused both saved raw JSON files, skipped both batch IDs as already loaded, and all 32 dbt checks plus 10 pytest tests passed again.

## Data quality findings

- 2 raw rows have `closed_date` earlier than `created_date`; staging keeps the row but nulls `closed_at` and `resolution_hours`. Singular test `assert_valid_timestamps` passes after that rule.
- 26,955 rows have a valid `closed_at`; 547 have no usable close time. 573 rows are not status `Closed` (In Progress 404, Open 112, Assigned 34, Pending 16, Started 7); 26 rows have a close time without status `Closed`.
- 288 of 27,502 requests (1.05%) have null latitude or longitude.
- No null `created_date`; no case where `status = 'Closed'` has a null `closed_at`.
- 26,929 requests are Closed (97.92%); average resolution 205.05 h, median 20.5 h.

## Daily volume

| Date | Requests | Closed % | Avg resolution h |
|---|---:|---:|---:|
| 2026-01-01 | 8,292 | 98.12 | 147.90 |
| 2026-01-02 | 10,381 | 97.70 | 243.34 |
| 2026-01-03 | 8,829 | 97.98 | 213.86 |

## Headline findings

- Top agencies: NYPD 11,099 (100% closed, median 1.17 h), HPD 10,743 (99.11%, median 79.10 h, 43.42% within 72 h), DSNY 1,294, DOT 1,146. EDC has 277 requests and 0% closed; TLC median 2,396.70 h; DOB median 420.04 h.
- Top complaint types: HEAT/HOT WATER 7,165 (26.05% of requests, 99.93% closed, median 67.91 h); Illegal Parking 3,842 (13.97%, median 1.46 h); Noise - Residential 3,304 (12.01%, median 1.01 h); Blocked Driveway 1,480 (5.38%, median 1.58 h).
- Noise - Helicopter has 277 requests and 0% closed; UNSANITARY CONDITION has 814 requests and median 360.22 h; PLUMBING 641 and median 219.92 h.
- Boroughs: Brooklyn 8,180; Bronx 6,303; Queens 6,196; Manhattan 5,994 (95.06% closed, avg 242.71 h); Staten Island 808; Unspecified 21.

## Tests

- `dbt build` (each of 4 runs): 32/32 pass = 6 models + 24 schema tests (unique, not_null, accepted_values) + 2 singular tests (`assert_mart_totals_match_fct`, `assert_valid_timestamps`).
- `pytest -q`: 10 passed in 13.77 s. `tests/test_loader.py` has 9 tests: field normalisation, URL/offset building, date validation, append-only raw loading, pagination, retries, page-cap failure, response validation, and same-second batches receiving sequence 1 and 2 with full-precision timestamps.
- `tests/test_models.py` loads a deterministic 7-row fixture into a temporary DuckDB and runs `dbt build` three times (full, overlapping incremental batch loaded in the same wall-clock second, no-op). It asserts staging count and dedupe, `load_batches` sequence values, the `batch_seq` watermark, upsert of an overlapping key, the 32 dbt checks, marts, lineage, HTML dashboard and SVG chart. Earlier fixture testing caught a real staging bug (`when null` never matched, so null boroughs became `Other`); fixed with `is null` checks.
- `dbt docs generate` wrote `target/manifest.json` (735 KB) and `target/catalog.json` (12 KB); `scripts/build_lineage.py` extracted 6 models, 1 source and 6 edges into [lineage.md](lineage.md).

## Not verified

- Only 3 days of data and 2 overlapping Socrata windows (27,502 deduped requests). The Q1 2026 window has 1,025,744 requests; it was not loaded.
- No Socrata app token was used (anonymous, rate-limited API); one real 503 was retried. The loader pages up to 20 x 50,000 rows and fails loudly at the cap.
- No scheduler (cron/Airflow) or cloud warehouse (Postgres/BigQuery/Snowflake); DuckDB local file only.
- `dbt docs generate` ran, but the interactive docs UI (`dbt docs serve`) was not opened in a browser.
- The loader supports one writer process against a local DuckDB file; concurrent writers and cloud warehouses were not tested or built.
