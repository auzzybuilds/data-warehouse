"""Render reports/dashboard.svg from DuckDB marts."""

from __future__ import annotations

import argparse
import html
from pathlib import Path

import duckdb

W, H = 980, 620
BG, PANEL, GRID = "#0b1220", "#0d2137", "#1e3a56"
TEXT, MUTED, BLUE, TEAL, AMBER = "#dbe7f5", "#9fb3c8", "#38bdf8", "#2dd4bf", "#fbbf24"


def date_range_label(min_date, max_date) -> str:
    if min_date.year == max_date.year and min_date.month == max_date.month:
        return f"{min_date:%b} {min_date.day}-{max_date.day}, {max_date.year}"
    return f"{min_date:%b} {min_date.day}, {min_date.year} - {max_date:%b} {max_date.day}, {max_date.year}"


def panel(x, y, w, h, title):
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="{PANEL}" stroke="{GRID}"/>'
        f'<text x="{x + 12}" y="{y + 20}" fill="#7dd3fc" font-size="12">{html.escape(title)}</text>'
    )


def bar_panel(x, y, w, h, title, labels, values, color, label_width=150):
    parts = [panel(x, y, w, h, title)]
    top = max(values) or 1
    max_bar = w - label_width - 68
    row_h = (h - 46) / max(len(values), 1)
    for i, (label, value) in enumerate(zip(labels, values)):
        ly = y + 36 + i * row_h
        bw = max(4, value / top * max_bar)
        parts.append(f'<text x="{x + label_width - 8}" y="{ly + 10:.0f}" fill="{MUTED}" font-size="9" text-anchor="end">{html.escape(str(label))}</text>')
        parts.append(f'<rect x="{x + label_width}" y="{ly:.0f}" width="{bw:.1f}" height="11" rx="2" fill="{color}"/>')
        parts.append(f'<text x="{x + label_width + bw + 6:.1f}" y="{ly + 10:.0f}" fill="{TEXT}" font-size="8">{value:,}</text>')
    return "".join(parts)


def column_panel(x, y, w, h, title, labels, values, color):
    parts = [panel(x, y, w, h, title)]
    top = max(values) or 1
    base = y + h - 28
    plot_h = h - 62
    slot = (w - 40) / max(len(values), 1)
    for i, (label, value) in enumerate(zip(labels, values)):
        bh = value / top * plot_h
        bx = x + 20 + i * slot + slot * 0.2
        bw = slot * 0.6
        by = base - bh
        parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{color}"/>')
        parts.append(f'<text x="{bx + bw / 2:.1f}" y="{by - 6:.1f}" fill="{TEXT}" font-size="8" text-anchor="middle">{value:,}</text>')
        parts.append(f'<text x="{bx + bw / 2:.1f}" y="{base + 15}" fill="{MUTED}" font-size="8" text-anchor="middle">{html.escape(str(label))}</text>')
    return "".join(parts)


def build_preview(db_path: str | Path = "data/warehouse.duckdb", out_path: str | Path = "reports/dashboard.svg") -> str:
    con = duckdb.connect(str(db_path), read_only=True)
    total, closed_pct, median_h, min_d, max_d = con.execute(
        "select count(*), round(100.0 * count(*) filter (where is_closed) / count(*), 2), "
        "round(median(resolution_hours), 2), min(created_date), max(created_date) "
        "from main.fct_service_requests"
    ).fetchone()
    raw_batches = con.execute(
        "select batch_id, count(*) from raw.service_requests group by 1 order by min(ingested_at), batch_id"
    ).fetchall()
    daily = con.execute(
        "select strftime(created_date, '%b %d') as d, sum(requests) as requests "
        "from main.mart_daily_requests group by created_date order by created_date"
    ).fetchall()
    agencies = con.execute(
        "select agency, requests from main.mart_agency_performance order by requests desc limit 5"
    ).fetchall()
    types = con.execute(
        "select complaint_type, requests from main.mart_complaint_types order by requests desc limit 5"
    ).fetchall()
    boroughs = con.execute(
        "select borough, sum(requests) as requests from main.mart_daily_requests "
        "group by borough order by requests desc"
    ).fetchall()
    con.close()

    batch_text = ", ".join(f"{name}: {n:,}" for name, n in raw_batches)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Segoe UI,Arial,sans-serif">',
        f'<rect width="{W}" height="{H}" rx="10" fill="{BG}"/>',
        f'<text x="24" y="32" fill="#edf5ff" font-size="18" font-weight="700">NYC 311 Service Requests - {date_range_label(min_d, max_d)} - {total:,} unique requests</text>',
        f'<text x="24" y="51" fill="{MUTED}" font-size="10">DuckDB + dbt - {closed_pct:.2f}% closed - median resolution {median_h:.2f} h - '
        f'{len(raw_batches)} raw batches ({html.escape(batch_text)})</text>',
    ]
    parts.append(column_panel(24, 72, 444, 250, "Daily volume (requests)", [d for d, _ in daily], [v for _, v in daily], BLUE))
    parts.append(bar_panel(492, 72, 464, 250, "Top agencies by requests", [n for n, _ in agencies], [v for _, v in agencies], TEAL, 90))
    parts.append(bar_panel(24, 340, 444, 250, "Top complaint types by requests", [n for n, _ in types], [v for _, v in types], AMBER, 150))
    parts.append(bar_panel(492, 340, 464, 250, "Requests by borough", [n for n, _ in boroughs], [v for _, v in boroughs], BLUE, 100))
    parts.append("</svg>")
    text = "\n".join(parts) + "\n"
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target} ({len(text.encode()):,} bytes)")
    return text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/warehouse.duckdb")
    parser.add_argument("--out", default="reports/dashboard.svg")
    args = parser.parse_args()
    build_preview(args.db, args.out)


if __name__ == "__main__":
    main()
