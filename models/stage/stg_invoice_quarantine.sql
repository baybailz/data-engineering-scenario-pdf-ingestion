-- Stage over the quarantine table. Rejects are data, not a log line.
with source as (
    select * from {{ ref('invoice_quarantine') }}
)

select
    source_file,
    reason,
    field as failed_field,
    detail,
    model_name
from source
