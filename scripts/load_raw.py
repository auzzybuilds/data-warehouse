"""Fetch NYC 311 requests from Socrata and append them to DuckDB raw.service_requests."""
import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

API_URL = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
FIELDS = [
    "unique_key", "created_date", "closed_date", "agency", "agency_name",
    "complaint_type", "descriptor", "incident_zip", "borough", "status",
    "latitude", "longitude",
]
MAX_LIMIT = 50000


def validate_window(start: str, end: str) -> None:
    """Validate YYYY-MM-DD dates and require end > start (end is exclusive)."""
    parsed = []
    for name, value in (("--start", start), ("--end", end)):
        try:
            parsed.append(datetime.strptime(value, "%Y-%m-%d"))
        except ValueError as exc:
            raise ValueError(f"{name} must be YYYY-MM-DD: {value!r}") from exc
    if parsed[1] <= parsed[0]:
        raise ValueError(f"--end ({end}) must be after --start ({start})")


def build_url(start: str, end: str, limit: int, offset: int = 0) -> str:
    params = {
        "$select": ",".join(FIELDS),
        "$where": f"created_date >= '{start}T00:00:00.000' AND created_date < '{end}T00:00:00.000'",
        "$order": "created_date ASC, unique_key ASC",
        "$limit": str(limit),
    }
    if offset:
        params["$offset"] = str(offset)
    return API_URL + "?" + urllib.parse.urlencode(params)


def fetch_page(url: str, attempts: int = 4) -> list[dict]:
    """Fetch one Socrata page, retrying HTTP, URL, and timeout failures."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(url, headers={"User-Agent": "nyc311-warehouse/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                data = json.load(response)
            if not isinstance(data, list):
                raise RuntimeError(f"Unexpected Socrata response: {str(data)[:200]}")
            return data
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt == attempts:
                break
            time.sleep(2 * attempt)
    raise RuntimeError(f"Socrata request failed after {attempts} attempts: {last_error}")


def fetch(
    start: str, end: str, limit: int, attempts: int = 4, max_pages: int = 20
) -> list[dict]:
    """Fetch every page for the window; fail loudly if max_pages is reached."""
    validate_window(start, end)
    records: list[dict] = []
    offset = 0
    for page_number in range(1, max_pages + 1):
        page = fetch_page(build_url(start, end, limit, offset), attempts=attempts)
        records.extend(page)
        if len(page) < limit:
            return records
        offset += len(page)
        if page_number == max_pages:
            raise RuntimeError(
                f"reached max_pages={max_pages} with full pages of {limit} rows; "
                "narrow the window or raise --max-pages"
            )
    return records


def normalise_records(records: list[dict]) -> list[dict[str, str | None]]:
    """Keep selected fields as text or None."""
    return [
        {field: None if record.get(field) is None else str(record.get(field)) for field in FIELDS}
        for record in records
    ]


def ensure_raw_table(con: duckdb.DuckDBPyConnection) -> None:
    """Create raw tables and migrate legacy raw rows that have no batch_seq."""
    columns = ", ".join(f'"{field}" VARCHAR' for field in FIELDS)
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute(
        f"CREATE TABLE IF NOT EXISTS raw.service_requests "
        f"({columns}, ingested_at TIMESTAMP, batch_id VARCHAR, batch_seq BIGINT)"
    )
    con.execute("ALTER TABLE raw.service_requests ADD COLUMN IF NOT EXISTS ingested_at TIMESTAMP")
    con.execute("ALTER TABLE raw.service_requests ADD COLUMN IF NOT EXISTS batch_id VARCHAR")
    con.execute("ALTER TABLE raw.service_requests ADD COLUMN IF NOT EXISTS batch_seq BIGINT")
    con.execute(
        "CREATE TABLE IF NOT EXISTS raw.load_batches ("
        "batch_seq BIGINT PRIMARY KEY, batch_id VARCHAR, ingested_at TIMESTAMP, row_count BIGINT)"
    )
    missing = con.execute(
        "SELECT count(*) FROM raw.service_requests "
        "WHERE batch_seq IS NULL AND batch_id IS NOT NULL"
    ).fetchall()[0][0]
    if missing:
        con.execute(
            "INSERT INTO raw.load_batches (batch_seq, batch_id, ingested_at, row_count) "
            "SELECT max_seq + row_number() OVER (ORDER BY first_ingested, batch_id), "
            "batch_id, first_ingested, n "
            "FROM (SELECT batch_id, min(ingested_at) AS first_ingested, count(*) AS n "
            "FROM raw.service_requests "
            "WHERE batch_id IS NOT NULL "
            "AND batch_id NOT IN (SELECT batch_id FROM raw.load_batches WHERE batch_id IS NOT NULL) "
            "GROUP BY batch_id) batches "
            "CROSS JOIN (SELECT coalesce(max(batch_seq), 0) AS max_seq FROM raw.load_batches) last_seq"
        )
        con.execute(
            "UPDATE raw.service_requests SET batch_seq = ("
            "SELECT b.batch_seq FROM raw.load_batches b "
            "WHERE b.batch_id = raw.service_requests.batch_id "
            "ORDER BY b.batch_seq DESC LIMIT 1) "
            "WHERE batch_seq IS NULL"
        )


def batch_loaded(db_path: str | Path, batch_id: str) -> bool:
    """Return True when batch_id is already recorded in raw.load_batches."""
    path = Path(db_path)
    if not path.exists():
        return False
    con = duckdb.connect(str(path), read_only=True)
    try:
        found = con.execute(
            "SELECT count(*) FROM raw.load_batches WHERE batch_id = ?", [batch_id]
        ).fetchall()[0][0]
    except duckdb.CatalogException:
        return False
    finally:
        con.close()
    return found > 0


def append_raw(
    db_path: str | Path,
    records: list[dict],
    batch_id: str,
    ingested_at: datetime | None = None,
) -> int:
    """Append one batch and assign it the next batch_seq watermark."""
    rows = normalise_records(records)
    if not rows:
        return 0
    stamp = ingested_at or datetime.now(timezone.utc).replace(tzinfo=None)
    frame = pd.DataFrame(rows, columns=FIELDS)
    frame["ingested_at"] = stamp
    frame["batch_id"] = batch_id
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        ensure_raw_table(con)
        con.execute("BEGIN TRANSACTION")
        batch_seq = con.execute(
            "SELECT coalesce(max(batch_seq), 0) + 1 FROM raw.load_batches"
        ).fetchall()[0][0]
        frame["batch_seq"] = batch_seq
        con.register("batch_frame", frame)
        cols = ", ".join(f'"{c}"' for c in [*FIELDS, "ingested_at", "batch_id", "batch_seq"])
        con.execute(f"INSERT INTO raw.service_requests SELECT {cols} FROM batch_frame")
        con.unregister("batch_frame")
        con.execute(
            "INSERT INTO raw.load_batches (batch_seq, batch_id, ingested_at, row_count) "
            "VALUES (?, ?, ?, ?)",
            [batch_seq, batch_id, stamp, len(rows)],
        )
        con.execute("COMMIT")
    except Exception:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        con.close()
    return len(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2026-01-01")
    parser.add_argument("--end", default="2026-01-03")
    parser.add_argument("--limit", type=int, default=MAX_LIMIT, help="rows per page (max 50000)")
    parser.add_argument("--max-pages", type=int, default=20)
    parser.add_argument("--db", default="data/warehouse.duckdb")
    parser.add_argument("--raw-dir", default="data/raw")
    parser.add_argument("--batch-id", default=None)
    parser.add_argument("--input", default=None, help="read a saved JSON file instead of the API")
    parser.add_argument(
        "--skip-if-loaded",
        action="store_true",
        help="exit 0 without loading when batch-id is already in raw.load_batches",
    )
    args = parser.parse_args()
    if not 1 <= args.limit <= MAX_LIMIT:
        parser.error(f"--limit must be 1..{MAX_LIMIT}")
    if args.max_pages < 1:
        parser.error("--max-pages must be at least 1")
    try:
        validate_window(args.start, args.end)
    except ValueError as exc:
        parser.error(str(exc))

    batch_id = args.batch_id or f"{args.start}_{args.end}"
    if args.skip_if_loaded and batch_loaded(args.db, batch_id):
        print(f"batch={batch_id} skipped (already loaded in {args.db})")
        return 0
    try:
        if args.input:
            records = json.loads(Path(args.input).read_text())
        else:
            records = fetch(args.start, args.end, args.limit, max_pages=args.max_pages)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    raw_dir = Path(args.raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_file = raw_dir / f"311_{batch_id}.json"
    raw_file.write_text(json.dumps(records))
    appended = append_raw(args.db, records, batch_id)
    print(
        f"batch={batch_id} fetched={len(records)} appended={appended} "
        f"raw_file={raw_file} db={args.db}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
