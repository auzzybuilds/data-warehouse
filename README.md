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
bash scripts/run_pipeline.sh
```

The script creates `.venv`, resets `data/warehouse.duckdb`, loads two overlapping Socrata windows (Jan 1-3 and Jan 2-4, 2026), runs `dbt build` three times, then rebuilds docs, CSVs, HTML, SVG and runs `pytest` (exit 0 on 2026-12-17 UTC). Raw JSON stays in `data/raw/` (gitignored).
