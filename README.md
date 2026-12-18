# NYC 311 Service Requests Data Warehouse

[![CI](https://github.com/auzzybuilds/data-warehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/auzzybuilds/data-warehouse/actions/workflows/ci.yml)

DuckDB + dbt ELT warehouse over NYC Open Data 311 requests. A Python loader appends Socrata batches to DuckDB; dbt builds staging, an enriched view, an incremental fact table and three tested marts.

![Warehouse dashboard](reports/dashboard.svg)

**Real result:** 2 overlapping Socrata batches = 37,883 raw rows -> 27,502 unique requests (10,381 keys replaced on incremental load); 97.92% closed, median resolution 20.5 h; NYPD 11,099 requests, HPD 10,743, HEAT/HOT WATER 7,165.

## Run from a fresh clone

Needs Python 3.10+, network access and about 100 MB of disk.

```bash
git clone https://github.com/auzzybuilds/data-warehouse.git
cd data-warehouse
bash scripts/run_pipeline.sh --fresh
```

`--fresh` removes `data/warehouse.duckdb` and its WAL first, so this run starts clean. The script creates `.venv`, loads two overlapping Socrata windows (Jan 1-3 and Jan 2-4, 2026), runs `dbt build` three times, then rebuilds docs, CSVs, HTML, SVG and runs `pytest`.

Without flags the script is non-destructive: it keeps `data/warehouse.duckdb`, reuses saved `data/raw/311_<batch>.json` when present, and skips any batch ID that is already in `raw.load_batches`. A fresh clone has no saved JSON, so the first run fetches from Socrata and saves it in `data/raw/` (gitignored).

```bash
# Offline rerun: use saved raw JSON only, never call Socrata.
bash scripts/run_pipeline.sh --offline

# Reload one saved batch file directly.
.venv/bin/python scripts/load_raw.py --input data/raw/311_20260101_0103.json --batch-id 20260101_0103
```

The offline fixture path is `pytest`: `tests/test_models.py` builds the full dbt project on a deterministic 7-row fixture with no network or saved live JSON.

## Architecture

```
Socrata API
  -> raw.service_requests (append-only text rows + ingested_at, batch_id, batch_seq)
  -> raw.load_batches (one row per load: batch_seq, batch_id, ingested_at, row_count)
  -> stg_service_requests (typed, boroughs normalised, newest batch_seq per unique_key)
  -> int_requests_enriched -> fct_service_requests (incremental delete+insert)
     -> mart_daily_requests | mart_agency_performance | mart_complaint_types
  -> reports/*.csv, dashboard.html, dashboard.svg, docs/lineage.md
```

The incremental watermark is `batch_seq`, not the clock. `fct_service_requests` selects only `batch_seq > max(batch_seq)` in the fact table and runs delete+insert on `unique_key`. `ingested_at` keeps full microsecond precision. Two batches loaded in the same second still get sequence 1 and 2, so no rows are lost.

Stack: Python 3.12, dbt Core 1.12.8, dbt-duckdb 1.12.0, DuckDB 2.0.1, pandas 3.1.2, pytest 9.2.0.

## Measured results (2026-12-17 UTC)

| Step | Measured |
|---|---|
| Raw loads | Batch 1: 18,673 rows; batch 2: 19,210 rows; 37,883 raw rows; 10,381 keys in both batches |
| dbt builds | 32/32 pass each: full refresh 18,673 rows; no-op 0 rows; incremental 19,210 rows processed (10,381 replaced + 8,829 added); no-op 0 rows |
| Warehouse | 27,502 unique requests, Jan 1-3 2026; 26,929 Closed (97.92%); avg resolution 205.05 h, median 20.5 h; 15 agencies, 137 complaint types |

Daily volume: Jan 1 8,292; Jan 2 10,381; Jan 3 8,829. NYPD 11,099 (median 1.17 h), HPD 10,743 (43.42% within 72 h), HEAT/HOT WATER 7,165 (median 67.91 h). Data quality: 2 raw rows had `closed_date` before `created_date` (nulled in staging); 288 requests (1.05%) lack coordinates.

`bash scripts/run_pipeline.sh --fresh` and then `bash scripts/run_pipeline.sh --offline` both exited 0 on 2026-12-17 UTC; the offline rerun skipped both already-loaded batch IDs and all 32 dbt checks passed.

Full tables: [docs/RESULTS.md](docs/RESULTS.md), [docs/MARTS.md](docs/MARTS.md), [docs/lineage.md](docs/lineage.md); CSVs in `reports/`.

## Tests and CI

10 tests passed locally in 13.77 s on 2026-12-17 UTC (9 loader tests and 1 fixture test). CI runs pytest on every push.

The fixture test runs `dbt build` three times on a deterministic 7-row fixture: full load, a second batch with the same wall-clock second as the first (12:00:00.25 and 12:00:00.75), and a no-op run. It checks staging cleanup and dedupe, the `batch_seq` watermark, delete+insert upsert of an overlapping key, all 32 dbt checks, mart values, lineage, HTML and SVG. Earlier fixture testing caught a real SQL bug: `when null` never matched, so empty boroughs became `Other` instead of `Unspecified`.

## Limits

- 3 days / 2 batches only (27,502 unique requests); the Q1 2026 window has 1,025,744 requests and was not loaded.
- Local DuckDB file only: no cloud warehouse, scheduler, concurrent writers or exposures. The loader is one process, one file. `dbt docs generate` ran; `dbt docs serve` was not opened in a browser.
- Socrata is anonymous, 50,000 rows/page, up to 20 pages; hitting the cap fails instead of silently truncating. One real 503 was retried during an earlier run.

## License

MIT © 2026 Auzzy. See [LICENSE](LICENSE).
