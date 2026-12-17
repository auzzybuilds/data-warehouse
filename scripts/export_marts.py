"""Export mart tables to CSV snapshots in reports/."""

from pathlib import Path

import duckdb

EXPORTS = {
    "mart_daily_requests": "select * from main.mart_daily_requests order by created_date, borough",
    "mart_agency_performance": "select * from main.mart_agency_performance order by requests desc",
    "mart_complaint_types": "select * from main.mart_complaint_types order by requests desc",
    "daily_totals": (
        "select strftime(created_date, '%Y-%m-%d') as created_date, sum(requests) as requests, "
        "round(100.0 * sum(closed_requests) / sum(requests), 2) as closed_pct "
        "from main.mart_daily_requests group by 1 order by 1"
    ),
}


def main() -> None:
    out = Path("reports")
    out.mkdir(exist_ok=True)
    con = duckdb.connect("data/warehouse.duckdb", read_only=True)
    for name, sql in EXPORTS.items():
        con.execute(f"COPY ({sql}) TO '{out / (name + '.csv')}' (HEADER, DELIMITER ',')")
        print(f"wrote reports/{name}.csv")
    con.close()


if __name__ == "__main__":
    main()
