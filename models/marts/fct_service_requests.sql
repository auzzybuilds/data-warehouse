{{ config(
    materialized='incremental',
    unique_key='unique_key',
    incremental_strategy='delete+insert',
    on_schema_change='sync_all_columns'
) }}

select * from {{ ref('int_requests_enriched') }}
{% if is_incremental() %}
where batch_seq > (
    select coalesce(max(batch_seq), -1)
    from {{ this }}
)
{% endif %}
