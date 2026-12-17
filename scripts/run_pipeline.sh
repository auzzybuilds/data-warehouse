#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

FRESH=0
OFFLINE=0
for arg in "$@"; do
  case "$arg" in
    --fresh) FRESH=1 ;;
    --offline) OFFLINE=1 ;;
    -h|--help)
      echo "Usage: bash scripts/run_pipeline.sh [--fresh] [--offline]"
      echo "  default   keep the local warehouse and reuse saved data/raw/311_<batch>.json"
      echo "  --fresh   delete data/warehouse.duckdb before loading"
      echo "  --offline never call Socrata; fail if a saved raw JSON file is missing"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg (try --help)" >&2
      exit 2
      ;;
  esac
done

if [ ! -x .venv/bin/dbt ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

export DBT_PROFILES_DIR=.

if [ "$FRESH" -eq 1 ]; then
  echo "fresh run: removing data/warehouse.duckdb and its WAL"
  rm -f data/warehouse.duckdb data/warehouse.duckdb.wal
fi

load_batch() {
  local start="$1"
  local end="$2"
  local batch_id="$3"
  local raw_file="data/raw/311_${batch_id}.json"
  if [ -f "$raw_file" ]; then
    echo "using saved raw file $raw_file"
    .venv/bin/python scripts/load_raw.py --start "$start" --end "$end" \
      --batch-id "$batch_id" --input "$raw_file" --skip-if-loaded
  elif [ "$OFFLINE" -eq 1 ]; then
    echo "ERROR: offline mode needs $raw_file; run once without --offline to fetch it" >&2
    exit 1
  else
    .venv/bin/python scripts/load_raw.py --start "$start" --end "$end" \
      --batch-id "$batch_id" --skip-if-loaded
  fi
}

# Batch 1: Jan 1-3, 2026. First build creates the incremental model.
load_batch 2026-01-01 2026-01-03 20260101_0103
.venv/bin/dbt build --profiles-dir . --project-dir .

# Batch 2: Jan 2-4, 2026 (overlaps Jan 2). Incremental run processes only new batch rows.
load_batch 2026-01-02 2026-01-04 20260102_0104
.venv/bin/dbt build --profiles-dir . --project-dir .

# Repeat with no new raw data: incremental model processes 0 rows, all tests still pass.
.venv/bin/dbt build --profiles-dir . --project-dir .

.venv/bin/dbt docs generate --profiles-dir . --project-dir .
.venv/bin/python scripts/build_lineage.py
.venv/bin/python scripts/export_marts.py
.venv/bin/python scripts/build_report.py
.venv/bin/python scripts/build_preview.py
.venv/bin/python -m pytest -q
