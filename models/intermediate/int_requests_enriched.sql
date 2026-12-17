{{ config(materialized='view') }}

select
    *,
    status = 'Closed' as is_closed,
    closed_at is not null and closed_at >= created_at as has_valid_closed_at,
    case
        when resolution_hours is not null and resolution_hours <= 72 then true
        when resolution_hours is not null then false
        else null
    end as resolved_within_72h
from {{ ref('stg_service_requests') }}
