# Mart snapshots - NYC 311, Jan 1-3 2026

Values after the fourth `dbt build` over 27,502 unique requests (2 overlapping Socrata batches, 37,883 raw rows). Exact CSV snapshots are in `reports/mart_agency_performance.csv`, `reports/mart_complaint_types.csv`, `reports/mart_daily_requests.csv`, and `reports/daily_totals.csv`. See [RESULTS.md](RESULTS.md) for run timings and data-quality notes.

## Agency scorecard (`mart_agency_performance`, all 15 rows)

| Agency | Requests | Closed | Closed % | Avg h | Median h | <=72 h % |
|---|---:|---:|---:|---:|---:|---:|
| NYPD | 11,099 | 11,099 | 100.00 | 2.23 | 1.17 | 100.00 |
| HPD | 10,743 | 10,647 | 99.11 | 287.72 | 79.10 | 43.42 |
| DSNY | 1,294 | 1,271 | 98.22 | 101.35 | 49.06 | 64.04 |
| DOT | 1,146 | 1,096 | 95.64 | 234.12 | 69.68 | 51.21 |
| DEP | 1,069 | 1,047 | 97.94 | 140.24 | 54.35 | 61.60 |
| DOB | 598 | 589 | 98.49 | 1,184.67 | 420.04 | 33.95 |
| DOHMH | 479 | 462 | 96.45 | 761.72 | 1,049.15 | 42.21 |
| EDC | 277 | 0 | 0.00 | - | - | - |
| TLC | 235 | 199 | 84.68 | 3,258.30 | 2,396.70 | 19.60 |
| DPR | 228 | 185 | 81.14 | 614.96 | 137.14 | 38.38 |
| DHS | 193 | 193 | 100.00 | 26.13 | 16.38 | 92.75 |
| DCWP | 116 | 116 | 100.00 | 462.86 | 520.54 | 31.03 |
| OOS | 23 | 23 | 100.00 | 894.51 | 886.18 | 0.00 |
| DOE | 1 | 1 | 100.00 | 93.00 | 93.00 | 0.00 |
| OTI | 1 | 1 | 100.00 | 818.71 | 818.71 | 0.00 |

EDC's 277 requests are all open with no closed date. `pct_within_72h` uses rows with a non-null `resolution_hours` in the denominator.

## Complaint types (`mart_complaint_types`, top 20)

| Complaint type | Requests | Share % | Closed % | Avg h | Median h |
|---|---:|---:|---:|---:|---:|
| HEAT/HOT WATER | 7,165 | 26.05 | 99.93 | 63.88 | 67.91 |
| Illegal Parking | 3,842 | 13.97 | 100.00 | 2.54 | 1.46 |
| Noise - Residential | 3,304 | 12.01 | 100.00 | 2.07 | 1.01 |
| Blocked Driveway | 1,480 | 5.38 | 100.00 | 2.50 | 1.58 |
| UNSANITARY CONDITION | 814 | 2.96 | 97.30 | 784.73 | 360.22 |
| PLUMBING | 641 | 2.33 | 97.66 | 623.77 | 219.92 |
| Noise - Street/Sidewalk | 563 | 2.05 | 100.00 | 1.44 | 0.75 |
| Water System | 466 | 1.69 | 98.71 | 159.79 | 8.16 |
| Noise - Commercial | 441 | 1.60 | 100.00 | 1.62 | 0.65 |
| PAINT/PLASTER | 434 | 1.58 | 96.77 | 607.15 | 198.94 |
| DOOR/WINDOW | 399 | 1.45 | 97.49 | 709.10 | 328.77 |
| Dirty Condition | 359 | 1.31 | 96.66 | 40.84 | 27.97 |
| Abandoned Vehicle | 356 | 1.29 | 100.00 | 3.37 | 2.07 |
| Street Condition | 334 | 1.21 | 94.01 | 78.72 | 55.16 |
| WATER LEAK | 321 | 1.17 | 99.38 | 899.49 | 441.97 |
| Traffic Signal Condition | 301 | 1.09 | 94.35 | 15.68 | 1.85 |
| Noise - Helicopter | 277 | 1.01 | 0.00 | - | - |
| GENERAL | 266 | 0.97 | 98.50 | 932.84 | 441.97 |
| ELECTRIC | 254 | 0.92 | 96.85 | 713.76 | 219.72 |
| Encampment | 248 | 0.90 | 100.00 | 15.61 | 1.62 |

## Borough mix (`fct_service_requests`, `is_airport` not defined here)

| Borough | Requests | Closed % | Avg h | Median h |
|---|---:|---:|---:|---:|
| Brooklyn | 8,180 | 98.51 | 192.01 | 15.21 |
| Bronx | 6,303 | 99.30 | 207.97 | 48.07 |
| Queens | 6,196 | 98.63 | 181.99 | 3.74 |
| Manhattan | 5,994 | 95.06 | 242.71 | 34.98 |
| Staten Island | 808 | 97.03 | 209.37 | 15.96 |
| Unspecified | 21 | 90.48 | 737.13 | 120.28 |

Daily and day-by-borough breakdowns are in `reports/daily_totals.csv` and `reports/mart_daily_requests.csv` (18 rows: 3 dates x 6 boroughs).
