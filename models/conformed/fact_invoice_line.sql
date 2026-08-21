-- Conformed: one row per item row of a landed invoice.
{{ config(unique_key='invoice_line_key') }}

with invoice_line as (
    select * from {{ ref('stg_invoice_line') }}
),

landed as (
    select trn_tbl_invoice.source_file from {{ ref('trn_tbl_invoice') }} as trn_tbl_invoice
),

kept as (
    select invoice_line.*
    from invoice_line
    inner join landed on invoice_line.source_file = landed.source_file
)

select
    {{ surrogate_key(['source_file', 'line_num']) }} as invoice_line_key,
    {{ surrogate_key(['source_file']) }} as invoice_key,
    source_file,
    line_num,
    description,
    qty,
    unit_price,
    line_total,
    current_timestamp as dbt_run_timestamp
from kept
