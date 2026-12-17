"""Build reports/dashboard.svg preview from DuckDB marts."""

from pathlib import Path

import duckdb

OUT = Path("reports/dashboard.svg")


def main() -> None:
    con = duckdb.connect("data/warehouse.duckdb", read_only=True)
    total, closed_pct, median_h = con.execute(
        "select count(*), round(100.0 * count(*) filter (where is_closed) / count(*), 2), "
        "round(median(resolution_hours), 2) from main.fct_service_requests"
    ).fetchone()
    daily = con.execute(
        "select strftime(created_date, '%b %d') as d, sum(requests) from main.mart_daily_requests group by 1 order by min(created_date)"
    ).fetchall()
    agencies = con.execute(
        "select agency, requests from main.mart_agency_performance order by requests desc limit 5"
    ).fetchall()
    types = con.execute(
        "select complaint_type, requests from main.mart_complaint_types order by requests desc limit 5"
    ).fetchall()
    con.close()
    w, h = 760, 280
    p = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" font-family="Segoe UI,Arial,sans-serif">',
        f'<rect width="{w}" height="{h}" rx="10" fill="#0b1220"/>',
        '<text x="20" y="28" fill="#edf5ff" font-size="16" font-weight="700">NYC 311 Warehouse - Jan 1-3, 2026</text>',
        f'<text x="20" y="45" fill="#6b84a1" font-size="10">DuckDB + dbt - {total:,} requests - {closed_pct:.2f}% closed - median {median_h:.2f} h - Jan 1-3 2026</text>',
        '<text x="20" y="72" fill="#7dd3fc" font-size="11">Daily volume</text>',
    ]
    top_daily = max(v for _, v in daily)
    for i, (label, value) in enumerate(daily):
        bh = value / top_daily * 130
        x = 34 + i * 52
        y = 225 - bh
        p.append(
            f'<rect x="{x}" y="{y:.1f}" width="34" height="{bh:.1f}" rx="3" fill="#38bdf8"/>'
            f'<text x="{x + 17}" y="{y - 5:.1f}" fill="#dbe7f5" font-size="9" text-anchor="middle">{value:,}</text>'
            f'<text x="{x + 17}" y="240" fill="#9fb3c8" font-size="9" text-anchor="middle">{label}</text>'
        )
    p.append('<text x="210" y="72" fill="#7dd3fc" font-size="11">Top agencies (requests)</text>')
    top_a = max(v for _, v in agencies)
    for i, (name, value) in enumerate(agencies):
        y = 86 + i * 28
        p.append(
            f'<text x="200" y="{y + 10}" fill="#9fb3c8" font-size="10" text-anchor="end">{name}</text>'
            f'<rect x="210" y="{y}" width="{value / top_a * 130:.1f}" height="12" rx="3" fill="#2dd4bf"/>'
            f'<text x="{210 + value / top_a * 130 + 6:.1f}" y="{y + 10}" fill="#edf5ff" font-size="9">{value:,}</text>'
        )
    p.append('<text x="440" y="72" fill="#7dd3fc" font-size="11">Top complaint types (requests)</text>')
    top_t = max(v for _, v in types)
    for i, (name, value) in enumerate(types):
        y = 86 + i * 28
        label = name if len(name) <= 20 else name[:19] + "."
        p.append(
            f'<text x="430" y="{y + 10}" fill="#9fb3c8" font-size="10" text-anchor="end">{label}</text>'
            f'<rect x="440" y="{y}" width="{value / top_t * 180:.1f}" height="12" rx="3" fill="#fbbf24"/>'
            f'<text x="{440 + value / top_t * 180 + 8:.1f}" y="{y + 10}" fill="#edf5ff" font-size="9">{value:,}</text>'
        )
    p.append("</svg>")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(p) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(chr(10).join(p).encode()):,} bytes)")


if __name__ == "__main__":
    main()
