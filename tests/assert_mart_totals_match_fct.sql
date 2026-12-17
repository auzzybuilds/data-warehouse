with fact_total as (
    select count(*) as requests from {{ ref('fct_service_requests') }}
),

daily_total as (
    select coalesce(sum(requests), 0) as requests from {{ ref('mart_daily_requests') }}
),

agency_total as (
    select coalesce(sum(requests), 0) as requests from {{ ref('mart_agency_performance') }}
)

select
    fact_total.requests as fact_requests,
    daily_total.requests as daily_requests,
    agency_total.requests as agency_requests
from fact_total
cross join daily_total
cross join agency_total
where fact_total.requests <> daily_total.requests
   or fact_total.requests <> agency_total.requests
