-- Stage: rename and type only. No business logic lives here.
with source as (
    select * from {{ ref('invoice_landing') }}
)

select
    source_file,
    invoice_number,
    vendor_name,
    invoice_date,
    due_date,
    currency,
    total_amount,
    page_count,
    expected_line_count,
    model_name,
    extract_seconds,
    tokens_per_second
from source
