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
    columns = ", ".join(f'"{field}" VARCHAR' for field in FIELDS)
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute(
        f"CREATE TABLE IF NOT EXISTS raw.service_requests ({columns}, ingested_at TIMESTAMP, batch_id VARCHAR)"
    )


def append_raw(
    db_path: str | Path,
    records: list[dict],
    batch_id: str,
    ingested_at: datetime | None = None,
) -> int:
    rows = normalise_records(records)
    if not rows:
        return 0
    stamp = ingested_at or datetime.now(timezone.utc).replace(tzinfo=None)
    frame = pd.DataFrame(rows, columns=FIELDS)
    frame["ingested_at"] = stamp.replace(microsecond=0)
    frame["batch_id"] = batch_id
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        ensure_raw_table(con)
        con.register("batch_frame", frame)
        cols = ", ".join(f'"{c}"' for c in [*FIELDS, "ingested_at", "batch_id"])
        con.execute(f"INSERT INTO raw.service_requests SELECT {cols} FROM batch_frame")
        con.unregister("batch_frame")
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
