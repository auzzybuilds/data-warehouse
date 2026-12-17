"""Unit tests for the Socrata loader helpers."""

import json
import urllib.error
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import duckdb
import pytest

from scripts.load_raw import (
    FIELDS,
    append_raw,
    batch_loaded,
    build_url,
    fetch,
    fetch_page,
    normalise_records,
    validate_window,
)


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


def test_build_url_encodes_window_order_limit_and_offset():
    query = parse_qs(urlparse(build_url("2026-01-01", "2026-01-03", 50000)).query)
    assert query["$limit"] == ["50000"]
    assert query["$order"] == ["created_date ASC, unique_key ASC"]
    assert "created_date >= '2026-01-01T00:00:00.000'" in query["$where"][0]
    assert "created_date < '2026-01-03T00:00:00.000'" in query["$where"][0]
    assert "$offset" not in query
    page_two = parse_qs(urlparse(build_url("2026-01-01", "2026-01-03", 50000, offset=50000)).query)
    assert page_two["$offset"] == ["50000"]


def test_validate_window_checks_dates_and_order():
    validate_window("2026-01-01", "2026-01-03")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        validate_window("2026/01/01", "2026-01-03")
    with pytest.raises(ValueError, match="must be after"):
        validate_window("2026-01-03", "2026-01-03")
    with pytest.raises(ValueError, match="must be after"):
        validate_window("2026-01-04", "2026-01-03")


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


def test_append_raw_same_second_batches_use_batch_sequence(tmp_path):
    db = tmp_path / "same_second.duckdb"
    first = [{"unique_key": "1", "created_date": "2026-01-01T00:00:00.000", "borough": "BRONX"}]
    second = [
        {"unique_key": "1", "created_date": "2026-01-01T00:00:00.000", "borough": "BRONX"},
        {"unique_key": "2", "created_date": "2026-01-02T00:00:00.000", "borough": "QUEENS"},
    ]
    assert batch_loaded(db, "same_1") is False
    # Same second, microsecond precision differs: the second batch must still be ordered last.
    assert append_raw(db, first, "same_1", datetime(2026, 12, 17, 12, 0, 0, 100000)) == 1
    assert append_raw(db, second, "same_2", datetime(2026, 12, 17, 12, 0, 0, 900000)) == 2
    assert batch_loaded(db, "same_1") is True
    assert batch_loaded(db, "same_2") is True
    assert batch_loaded(db, "missing") is False
    con = duckdb.connect(str(db), read_only=True)
    try:
        batches = con.execute(
            "select batch_seq, batch_id, cast(ingested_at as varchar), row_count "
            "from raw.load_batches order by batch_seq"
        ).fetchall()
        seqs = con.execute(
            "select batch_id, batch_seq from raw.service_requests order by unique_key, batch_id"
        ).fetchall()
    finally:
        con.close()
    assert batches == [
        (1, "same_1", "2026-12-17 12:00:00.1", 1),
        (2, "same_2", "2026-12-17 12:00:00.9", 2),
    ]
    assert seqs == [("same_1", 1), ("same_2", 2), ("same_2", 2)]


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_fetch_paginates_and_retries(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.URLError("temporary outage")
        if len(calls) == 2:
            return FakeResponse([{"unique_key": "1"}, {"unique_key": "2"}])
        return FakeResponse([{"unique_key": "3"}])

    sleeps = []
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda seconds: sleeps.append(seconds))

    records = fetch("2026-01-01", "2026-01-03", limit=2)
    assert [r["unique_key"] for r in records] == ["1", "2", "3"]
    assert len(calls) == 3
    assert sleeps == [2]
    first_query = parse_qs(urlparse(calls[0]).query)
    second_query = parse_qs(urlparse(calls[2]).query)
    assert "$offset" not in first_query
    assert second_query["$offset"] == ["2"]


def test_fetch_fails_after_retry_budget(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.URLError("down")

    sleeps = []
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda seconds: sleeps.append(seconds))
    with pytest.raises(RuntimeError, match="after 2 attempts"):
        fetch_page(build_url("2026-01-01", "2026-01-03", 10), attempts=2)
    assert len(calls) == 2 and sleeps == [2]


def test_fetch_fails_loudly_when_max_pages_is_hit(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        return FakeResponse([{"unique_key": "1"}, {"unique_key": "2"}])

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(RuntimeError, match="max_pages=2"):
        fetch("2026-01-01", "2026-01-03", limit=2, max_pages=2)
    assert len(calls) == 2


def test_fetch_rejects_unexpected_response_shape(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: FakeResponse({"error": True}))
    with pytest.raises(RuntimeError, match="Unexpected Socrata response"):
        fetch_page(build_url("2026-01-01", "2026-01-03", 10), attempts=1)
