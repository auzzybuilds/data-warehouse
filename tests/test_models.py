"""End-to-end dbt test on a deterministic fixture: staging, incremental fact, marts, report, preview."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import duckdb
import pytest

from scripts.build_lineage import build_lineage
from scripts.build_preview import build_preview
from scripts.build_report import build_report
from scripts.load_raw import append_raw

ROOT = Path(__file__).resolve().parents[1]


def record(
    unique_key,
    created_date,
    closed_date=None,
    agency="NYPD",
    agency_name="New York City Police Department",
    complaint_type="Illegal Parking",
    descriptor="",
    incident_zip="10001",
    borough="MANHATTAN",
    status="Closed",
    latitude="40.75",
    longitude="-73.99",
):
    return {
        "unique_key": unique_key,
        "created_date": created_date,
        "closed_date": closed_date,
        "agency": agency,
        "agency_name": agency_name,
        "complaint_type": complaint_type,
        "descriptor": descriptor,
        "incident_zip": incident_zip,
        "borough": borough,
        "status": status,
        "latitude": latitude,
        "longitude": longitude,
    }


BATCH_1 = [
    record("1", "2026-01-01T10:00:00.000", "2026-01-01T12:00:00.000"),
    record(
        "2", "2026-01-02T12:00:00.000", None,
        agency="HPD", agency_name="Department of Housing Preservation and Development",
        complaint_type="HEAT/HOT WATER", descriptor="APARTMENT ONLY", incident_zip="11201",
        borough="BROOKLYN", status="In Progress", latitude=None, longitude=None,
    ),
    record(
        "3", "2026-01-03T09:00:00.000", "2026-01-02T09:00:00.000",
        agency="HPD", agency_name="Department of Housing Preservation and Development",
        complaint_type="HEAT/HOT WATER", descriptor="APARTMENT ONLY", incident_zip="10451",
        borough="bronx", status="Closed", latitude="40.82", longitude="-73.92",
    ),
    record(
        "4", "2026-01-03T06:00:00.000", "2026-01-06T06:00:00.000",
        agency="DSNY", agency_name="Department of Sanitation", complaint_type="Noise - Residential",
        descriptor="Loud Music/Party", incident_zip="10301", borough="Staten Island",
        latitude="40.64", longitude="-74.08",
    ),
    record(
        "5", "2026-01-03T06:00:00.000", "2026-01-06T07:00:00.000",
        agency="DSNY", agency_name="Department of Sanitation", complaint_type="Noise - Residential",
        descriptor="Loud Music/Party", incident_zip="11375", borough="QUEENS",
        latitude="40.72", longitude="-73.85",
    ),
]

BATCH_2 = [
    record(
        "2", "2026-01-02T12:00:00.000", "2026-01-02T16:00:00.000",
        agency="HPD", agency_name="Department of Housing Preservation and Development",
        complaint_type="HEAT/HOT WATER", descriptor="APARTMENT ONLY", incident_zip="11201",
        borough="BROOKLYN", status="Closed", latitude="40.69", longitude="-73.99",
    ),
    record(
        "6", "2026-01-02T15:00:00.000", None,
        agency="EDC", agency_name="Economic Development Corporation",
        complaint_type="Noise - Helicopter", descriptor=None, incident_zip=None,
        borough=None, status="Open", latitude=None, longitude=None,
    ),
]


def dbt_executable() -> str:
    found = shutil.which("dbt")
    if found:
        return found
    candidate = Path(sys.executable).with_name("dbt")
    if candidate.exists():
        return str(candidate)
    raise RuntimeError("dbt executable not found; install requirements.txt first")


def run_dbt_build(db_path: Path, tmp_path: Path) -> Path:
    target_path = tmp_path / "target"
    env = os.environ.copy()
    env.update({
        "DBT_PROFILES_DIR": str(ROOT),
        "DBT_WAREHOUSE_PATH": str(db_path),
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
        "NO_COLOR": "1",
    })
    proc = subprocess.run(
        [
            dbt_executable(), "build",
            "--profiles-dir", str(ROOT),
            "--project-dir", str(ROOT),
            "--target-path", str(target_path),
            "--log-path", str(tmp_path / "logs"),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = re.sub(r"\x1b\[[0-9;]*m", "", proc.stdout + proc.stderr)
    assert proc.returncode == 0, output[-3000:]
    assert "PASS=32" in output, output[-2000:]
    return target_path


def rows(db_path: Path, sql: str) -> list[tuple]:
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_fixture_pipeline_incremental_and_artifacts(tmp_path):
    db_path = tmp_path / "warehouse.duckdb"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    assert append_raw(db_path, BATCH_1, "fixture_1", datetime(2026, 12, 17, 12, 0, 0, 250000)) == 5
    target = run_dbt_build(db_path, tmp_path)
    assert rows(db_path, "select count(*) from raw.service_requests") == [(5,)]
    assert rows(
        db_path,
        "select batch_seq, batch_id, cast(ingested_at as varchar), row_count "
        "from raw.load_batches order by batch_seq",
    ) == [(1, "fixture_1", "2026-12-17 12:00:00.25", 5)]
    assert rows(db_path, "select count(*) from main.stg_service_requests") == [(5,)]
    assert rows(db_path, "select count(*) from main.fct_service_requests") == [(5,)]
    assert rows(db_path, "select distinct batch_seq from main.fct_service_requests") == [(1,)]
    key3 = rows(
        db_path,
        "select closed_at, resolution_hours, borough from main.fct_service_requests where unique_key = '3'",
    )[0]
    assert key3 == (None, None, "Bronx")
    key2 = rows(db_path, "select status, closed_at from main.fct_service_requests where unique_key = '2'")[0]
    assert key2 == ("In Progress", None)
    assert rows(db_path, "select sum(requests) from main.mart_daily_requests") == [(5,)]
    assert rows(db_path, "select sum(requests) from main.mart_agency_performance") == [(5,)]

    # Batch 2 is appended in the same wall-clock second as batch 1 (both truncate to
    # 12:00:00 if microseconds are dropped) and overlaps key 2 while adding key 6.
    # The batch_seq watermark must still pick it up: delete+insert updates key 2 and adds key 6.
    assert append_raw(db_path, BATCH_2, "fixture_2", datetime(2026, 12, 17, 12, 0, 0, 750000)) == 2
    assert rows(
        db_path,
        "select batch_seq, batch_id, cast(ingested_at as varchar) "
        "from raw.load_batches order by batch_seq",
    ) == [
        (1, "fixture_1", "2026-12-17 12:00:00.25"),
        (2, "fixture_2", "2026-12-17 12:00:00.75"),
    ]
    assert rows(db_path, "select count(*) from raw.service_requests") == [(7,)]
    target = run_dbt_build(db_path, tmp_path)
    assert rows(db_path, "select count(*) from main.stg_service_requests") == [(6,)]
    assert rows(
        db_path,
        "select status, batch_seq from main.stg_service_requests where unique_key = '2'",
    ) == [("Closed", 2)]
    assert rows(
        db_path,
        "select unique_key, closed_at, borough, batch_seq from main.stg_service_requests "
        "where unique_key in ('3', '6') order by unique_key",
    ) == [("3", None, "Bronx", 1), ("6", None, "Unspecified", 2)]
    assert rows(db_path, "select count(*) from main.fct_service_requests") == [(6,)]
    assert rows(db_path, "select max(batch_seq) from main.fct_service_requests") == [(2,)]
    updated = rows(
        db_path,
        "select status, cast(closed_at as varchar), resolution_hours, is_closed "
        "from main.fct_service_requests where unique_key = '2'",
    )[0]
    assert updated == ("Closed", "2026-01-02 16:00:00", 4.0, True)
    new_row = rows(
        db_path,
        "select borough, status, is_closed, latitude from main.fct_service_requests where unique_key = '6'",
    )[0]
    assert new_row == ("Unspecified", "Open", False, None)
    assert rows(db_path, "select sum(requests) from main.mart_daily_requests") == [(6,)]
    assert rows(db_path, "select sum(requests) from main.mart_agency_performance") == [(6,)]
    assert rows(db_path, "select count(*) from main.mart_daily_requests") == [(6,)]

    hpd = rows(
        db_path,
        "select requests, closed_requests, closed_pct, avg_resolution_hours, median_resolution_hours, "
        "pct_within_72h from main.mart_agency_performance where agency = 'HPD'",
    )[0]
    assert hpd == (2, 2, 100.0, 4.0, 4.0, 100.0)
    dsny = rows(
        db_path,
        "select requests, closed_pct, avg_resolution_hours, median_resolution_hours, pct_within_72h "
        "from main.mart_agency_performance where agency = 'DSNY'",
    )[0]
    assert dsny == (2, 100.0, 72.5, 72.5, 50.0)
    edc = rows(
        db_path,
        "select requests, closed_requests, closed_pct, pct_within_72h from main.mart_agency_performance where agency = 'EDC'",
    )[0]
    assert edc == (1, 0, 0.0, None)
    noise = rows(
        db_path,
        "select requests, closed_pct, avg_resolution_hours, median_resolution_hours "
        "from main.mart_complaint_types where complaint_type = 'Noise - Residential'",
    )[0]
    assert noise == (2, 100.0, 72.5, 72.5)
    heat = rows(
        db_path,
        "select requests, closed_requests, closed_pct, median_resolution_hours "
        "from main.mart_complaint_types where complaint_type = 'HEAT/HOT WATER'",
    )[0]
    assert heat == (2, 2, 100.0, 4.0)

    # No new raw data: incremental fact stays unchanged and all dbt tests still pass.
    run_dbt_build(db_path, tmp_path)
    assert rows(db_path, "select count(*) from main.fct_service_requests") == [(6,)]
    assert rows(db_path, "select max(batch_seq) from main.fct_service_requests") == [(2,)]

    manifest = target / "manifest.json"
    assert manifest.exists()
    lineage = build_lineage(manifest, target / "catalog.json", tmp_path / "lineage.md")
    assert "6 models, 1 source, 26 data tests" in lineage
    assert "`assert_mart_totals_match_fct`" in lineage and "`assert_valid_timestamps`" in lineage

    html_path = tmp_path / "dashboard.html"
    html = build_report(db_path, html_path, manifest)
    assert "Jan 1-3, 2026" in html
    assert "2 raw batches (7 rows: fixture_1: 5, fixture_2: 2)" in html
    assert "1 overlapping keys" in html and "6 distinct keys" in html
    assert "dbt build: 6 models, 26 data tests" in html

    svg_path = tmp_path / "dashboard.svg"
    svg = build_preview(db_path, svg_path)
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "6 unique requests" in svg and "NYPD" in svg and "Noise - Residential" in svg
    assert "2 raw batches" in svg and svg_path.read_text(encoding="utf-8") == svg
