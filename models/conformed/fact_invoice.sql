-- Conformed: one row per invoice that landed. The grain is the document, not
-- the printed invoice number: the file is what arrived, the number is
-- something the model read off it.
{{ config(unique_key='invoice_key') }}

with invoice as (
    select * from {{ ref('trn_tbl_invoice') }}
)

select
    {{ surrogate_key(['source_file']) }} as invoice_key,
    {{ surrogate_key(['vendor_name']) }} as vendor_key,
    source_file,
    invoice_number,
    invoice_date,
    due_date,
    currency,
    total_amount,
    line_total_sum,
    line_count,
    field_count,
    verified_field_count,
    page_count,
    expected_line_count,
    is_total_consistent,
    has_due_date,
    all_fields_cited,
    are_lines_complete,
    model_name,
    extract_seconds,
    tokens_per_second,
    current_timestamp as dbt_run_timestamp
from invoice
