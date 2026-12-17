{{ config(materialized='table') }}

select
    created_date,
    borough,
    count(*) as requests,
    count(distinct complaint_type) as complaint_types,
    count(*) filter (where is_closed) as closed_requests,
    round(100.0 * count(*) filter (where is_closed) / count(*), 2) as closed_pct,
    round(avg(resolution_hours), 2) as avg_resolution_hours,
    round(median(resolution_hours), 2) as median_resolution_hours
from {{ ref('fct_service_requests') }}
group by 1, 2
