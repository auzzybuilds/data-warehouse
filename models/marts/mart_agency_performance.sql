{{ config(materialized='table') }}

select
    agency,
    agency_name,
    count(*) as requests,
    count(*) filter (where is_closed) as closed_requests,
    round(100.0 * count(*) filter (where is_closed) / count(*), 2) as closed_pct,
    round(avg(resolution_hours), 2) as avg_resolution_hours,
    round(median(resolution_hours), 2) as median_resolution_hours,
    round(
        100.0 * count(*) filter (where resolved_within_72h)
        / nullif(count(resolution_hours), 0),
        2
    ) as pct_within_72h
from {{ ref('fct_service_requests') }}
group by 1, 2
order by requests desc, agency
