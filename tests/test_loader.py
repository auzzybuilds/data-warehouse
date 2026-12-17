"""Unit tests for the Socrata loader helpers."""

from datetime import datetime
from urllib.parse import parse_qs, urlparse

import duckdb

from scripts.load_raw import FIELDS, append_raw, build_url, normalise_records


def test_normalise_records_keeps_selected_fields_as_text():
    records = [
        {"unique_key": 67352906, "created_date": "2026-01-01T00:00:00.000", "borough": "MANHATTAN", "extra": "drop"},
        {"unique_key": "67352907", "created_date": None},
    ]
    rows = normalise_records(records)
    assert [set(row) for row in rows] == [set(FIELDS), set(FIELDS)]
    assert rows[0]["unique_key"] == "67352906"
    assert rows[0]["borough"] == "MANHATTAN"
    assert "extra" not in rows[0]
    assert rows[1]["created_date"] is None
    assert rows[1]["agency"] is None


def test_build_url_encodes_window_order_and_limit():
    query = parse_qs(urlparse(build_url("2026-01-01", "2026-01-03", 50000)).query)
    assert query["$limit"] == ["50000"]
    assert query["$order"] == ["created_date ASC, unique_key ASC"]
    assert "created_date >= '2026-01-01T00:00:00.000'" in query["$where"][0]
    assert "created_date < '2026-01-03T00:00:00.000'" in query["$where"][0]


def test_append_raw_is_append_only_and_stamps_batch(tmp_path):
    db = tmp_path / "test.duckdb"
    first = [{"unique_key": "1", "created_date": "2026-01-01T00:00:00.000", "borough": "BRONX"}]
    second = [
        {"unique_key": "1", "created_date": "2026-01-01T00:00:00.000", "borough": "BRONX", "status": "Closed"},
        {"unique_key": "2", "created_date": "2026-01-02T00:00:00.000", "borough": "QUEENS"},
    ]
    assert append_raw(db, [], "empty") == 0
    assert append_raw(db, first, "batch_1", datetime(2026, 12, 17, 12, 0, 0)) == 1
    assert append_raw(db, second, "batch_2", datetime(2026, 12, 17, 12, 5, 0)) == 2
    con = duckdb.connect(str(db))
    try:
        total = con.execute("select count(*) from raw.service_requests").fetchone()[0]
        batches = con.execute(
            "select batch_id, count(*) from raw.service_requests group by 1 order by 1"
        ).fetchall()
        latest = con.execute(
            "select status from raw.service_requests where unique_key = '1' "
            "order by ingested_at desc limit 1"
        ).fetchone()[0]
    finally:
        con.close()
    assert total == 3
    assert batches == [("batch_1", 1), ("batch_2", 2)]
    assert latest == "Closed"
