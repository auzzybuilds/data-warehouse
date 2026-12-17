select unique_key, created_at, closed_at
from {{ ref('fct_service_requests') }}
where closed_at is not null
  and closed_at < created_at
