"""Build reports/dashboard.html from DuckDB."""
import argparse
import html
import json
from pathlib import Path

import duckdb

CSS = Path(__file__).with_name("dashboard.css").read_text(encoding="utf-8").strip()


def bars(labels, values, fmt, width=150):
    top = max(values) or 1
    rows = "".join(
        f'<div class="r"><span class="l">{html.escape(str(l))}</span><span class="b" '
        f'style="width:{max(2, v / top * width):.0f}px"></span><span class="v">{fmt.format(v)}</span></div>\n'
        for l, v in zip(labels, values)
    )
    return f'<div class="chart">\n{rows}</div>\n'


def date_range_label(min_date, max_date) -> str:
    if min_date.year == max_date.year and min_date.month == max_date.month:
        return f"{min_date:%b} {min_date.day}-{max_date.day}, {max_date.year}"
    return f"{min_date:%b} {min_date.day}, {min_date.year} - {max_date:%b} {max_date.day}, {max_date.year}"


def manifest_counts(manifest_path: str | Path) -> tuple[int, int] | None:
    path = Path(manifest_path)
    if not path.exists():
        return None
    try:
        nodes = json.loads(path.read_text(encoding="utf-8"))["nodes"].values()
    except (KeyError, ValueError, OSError):
        return None
    models = sum(1 for n in nodes if n.get("resource_type") == "model" and n.get("package_name") == "nyc311")
    tests = sum(1 for n in nodes if n.get("resource_type") == "test" and n.get("package_name") == "nyc311")
    return models, tests


def build_report(
    db_path: str | Path = "data/warehouse.duckdb",
    out_path: str | Path = "reports/dashboard.html",
    manifest_path: str | Path = "target/manifest.json",
) -> str:
    con = duckdb.connect(str(db_path), read_only=True)
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    raw_rows, raw_keys = q("select count(*), count(distinct unique_key) from raw.service_requests")[0]
    batches = q(
        "select batch_id, count(*) from raw.service_requests "
        "group by 1 order by min(ingested_at), batch_id"
    )
    overlap = q(
        "select count(*) from (select unique_key from raw.service_requests "
        "group by 1 having count(distinct batch_id) > 1)"
    )[0][0]
    total, closed, closed_pct, avg_h, median_h, agencies, ctypes, missing_geo, min_d, max_d = q(
        "select count(*), count(*) filter (where is_closed), "
        "round(100.0 * count(*) filter (where is_closed) / count(*), 2), "
        "round(avg(resolution_hours), 2), round(median(resolution_hours), 2), "
        "count(distinct agency), count(distinct complaint_type), "
        "count(*) filter (where latitude is null or longitude is null), "
        "min(created_date), max(created_date) from main.fct_service_requests"
    )[0]
    invalid_ts = q(
        "select count(*) from raw.service_requests where closed_date is not null "
        "and try_cast(closed_date as timestamp) < try_cast(created_date as timestamp)"
    )[0][0]
    daily = q("select strftime(created_date, '%Y-%m-%d'), sum(requests) from main.mart_daily_requests group by 1 order by 1")
    top_agency = q(
        "select agency, requests, closed_pct, median_resolution_hours, pct_within_72h "
        "from main.mart_agency_performance order by requests desc limit 6"
    )
    top_types = q("select complaint_type, requests from main.mart_complaint_types order by requests desc limit 6")
    con.close()

    range_label = date_range_label(min_d, max_d)
    bt = ", ".join(f"{name}: {n:,}" for name, n in batches)
    counts = manifest_counts(manifest_path)
    if counts:
        build_note = f"dbt build: {counts[0]} models, {counts[1]} data tests."
    else:
        build_note = "dbt build completed."
    cards = (
        f'<div class="cards"><div><b>{total:,}</b><span>requests in fct</span></div>'
        f'<div><b>{closed_pct:.2f}%</b><span>{closed:,} closed</span></div>'
        f'<div><b>{median_h:.1f} h</b><span>median resolution (avg {avg_h:.1f} h)</span></div>'
        f'<div><b>{agencies} / {ctypes}</b><span>agencies / complaint types</span></div></div>'
    )
    rows = "".join(
        f"<tr><td>{html.escape(r[0])}</td><td>{r[1]:,}</td><td>{r[2]:.2f}%</td><td>{r[3]}</td><td>{r[4]}</td></tr>"
        for r in top_agency
    )
    table = f"<table><tr><th>agency</th><th>requests</th><th>closed</th><th>median h</th><th>within 72h %</th></tr>{rows}</table>"
    parts = [
        "<h1>NYC 311 Service Requests - Warehouse Dashboard</h1>",
        f'<p class="sub">DuckDB + dbt (local) - {range_label} - {len(batches)} raw batches ({raw_rows:,} rows: '
        f"{html.escape(bt)}), {overlap:,} overlapping keys, {raw_keys:,} distinct keys</p>",
        cards,
        "<h2>Daily volume (requests)</h2>",
        bars([d for d, _ in daily], [v for _, v in daily], "{:,.0f}").rstrip(),
        "<h2>Agency scorecard (top 6)</h2>",
        table,
        "<h2>Top complaint types (requests)</h2>",
        bars([n for n, _ in top_types], [v for _, v in top_types], "{:,.0f}", 120).rstrip(),
        "<h2>Incremental proof and data quality</h2>",
        f"<p>{len(batches)} raw batches loaded {raw_rows:,} rows ({html.escape(bt)}); {overlap:,} keys appeared "
        f"in more than one batch, so staging keeps {raw_keys:,} unique requests. {html.escape(build_note)}</p>",
        f'<p class="sub">Data quality: {invalid_ts} raw rows had closed_at before created_at and were nulled in staging; '
        f"{missing_geo:,} requests ({missing_geo / total * 100:.2f}%) lack coordinates. "
        "Lineage: docs/lineage.md. CSVs: reports/*.csv.</p>",
    ]
    out = (
        '<!doctype html>\n<meta charset="utf-8">\n<title>NYC 311 Warehouse Dashboard</title>\n'
        f"<style>\n{CSS}\n</style>\n" + "\n".join(parts) + "\n</html>\n"
    )
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(out, encoding="utf-8")
    print(f"wrote {target} ({len(out.encode()):,} bytes)")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/warehouse.duckdb")
    parser.add_argument("--out", default="reports/dashboard.html")
    parser.add_argument("--manifest", default="target/manifest.json")
    args = parser.parse_args()
    build_report(args.db, args.out, args.manifest)


if __name__ == "__main__":
    main()
