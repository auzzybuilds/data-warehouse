{{ config(materialized='view') }}

with source as (
    select * from {{ source('raw', 'service_requests') }}
),

typed as (
    select
        cast(unique_key as varchar) as unique_key,
        try_cast(created_date as timestamp) as created_at,
        try_cast(closed_date as timestamp) as closed_at,
        trim(agency) as agency,
        trim(agency_name) as agency_name,
        trim(complaint_type) as complaint_type,
        nullif(trim(descriptor), '') as descriptor,
        nullif(trim(incident_zip), '') as incident_zip,
        upper(trim(borough)) as borough_raw,
        trim(status) as status,
        try_cast(latitude as double) as latitude,
        try_cast(longitude as double) as longitude,
        ingested_at,
        batch_id,
        batch_seq
    from source
),

deduped as (
    select
        *,
        row_number() over (
            partition by unique_key
            order by batch_seq desc, ingested_at desc, batch_id desc
        ) as rn
    from typed
    where unique_key is not null and created_at is not null
)

select
    unique_key,
    created_at,
    case
        when closed_at is not null and closed_at >= created_at then closed_at
    end as closed_at,
    agency,
    agency_name,
    complaint_type,
    descriptor,
    incident_zip,
    case
        when borough_raw is null or borough_raw = '' then 'Unspecified'
        when borough_raw = 'STATEN ISLAND' then 'Staten Island'
        when borough_raw = 'QUEENS' then 'Queens'
        when borough_raw = 'BROOKLYN' then 'Brooklyn'
        when borough_raw = 'BRONX' then 'Bronx'
        when borough_raw = 'MANHATTAN' then 'Manhattan'
        when borough_raw = 'UNSPECIFIED' then 'Unspecified'
        else 'Other'
    end as borough,
    status,
    latitude,
    longitude,
    case
        when closed_at is not null and closed_at >= created_at
            then round(datediff('second', created_at, closed_at) / 3600.0, 2)
    end as resolution_hours,
    cast(created_at as date) as created_date,
    extract(hour from created_at) as created_hour,
    dayname(created_at) as created_day_name,
    ingested_at,
    batch_id,
    batch_seq
from deduped
where rn = 1
