#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/dbt ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

export DBT_PROFILES_DIR=.
# Local generated warehouse: rebuild from scratch so this script is reproducible.
rm -f data/warehouse.duckdb data/warehouse.duckdb.wal

# Batch 1: Jan 1-3, 2026. Full refresh of the incremental model.
.venv/bin/python scripts/load_raw.py --start 2026-01-01 --end 2026-01-03 --batch-id 20260101_0103
.venv/bin/dbt build --profiles-dir . --project-dir .

# Batch 2: Jan 2-4, 2026 (overlaps Jan 2). Incremental run processes only new batch rows.
.venv/bin/python scripts/load_raw.py --start 2026-01-02 --end 2026-01-04 --batch-id 20260102_0104
.venv/bin/dbt build --profiles-dir . --project-dir .

# Repeat with no new raw data: incremental model processes 0 rows, all tests still pass.
.venv/bin/dbt build --profiles-dir . --project-dir .

.venv/bin/dbt docs generate --profiles-dir . --project-dir .
.venv/bin/python scripts/build_lineage.py
.venv/bin/python scripts/export_marts.py
.venv/bin/python scripts/build_report.py
.venv/bin/python scripts/build_preview.py
.venv/bin/python -m pytest -q
