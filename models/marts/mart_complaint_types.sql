{{ config(materialized='table') }}

select
    complaint_type,
    count(*) as requests,
    round(100.0 * count(*) / sum(count(*)) over (), 2) as share_pct,
    count(*) filter (where is_closed) as closed_requests,
    round(100.0 * count(*) filter (where is_closed) / count(*), 2) as closed_pct,
    round(avg(resolution_hours), 2) as avg_resolution_hours,
    round(median(resolution_hours), 2) as median_resolution_hours
from {{ ref('fct_service_requests') }}
group by 1
order by requests desc, complaint_type
limit 20
