{{ config(
    materialized='incremental',
    unique_key='unique_key',
    incremental_strategy='delete+insert',
    on_schema_change='sync_all_columns'
) }}

select * from {{ ref('int_requests_enriched') }}
{% if is_incremental() %}
where ingested_at > (
    select coalesce(max(ingested_at), timestamp '1900-01-01 00:00:00')
    from {{ this }}
)
{% endif %}
