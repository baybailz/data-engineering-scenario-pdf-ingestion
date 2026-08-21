-- Conformed: the vendor dimension. The natural key is the vendor name as it
-- was read off the page; a vendor master would replace this with a real one.
{{ config(unique_key='vendor_key') }}

with vendor as (
    select
        trn_tbl_invoice.vendor_name,
        min(trn_tbl_invoice.currency) as billing_currency,
        min(trn_tbl_invoice.invoice_date) as first_invoice_date,
        max(trn_tbl_invoice.invoice_date) as last_invoice_date
    from {{ ref('trn_tbl_invoice') }} as trn_tbl_invoice
    group by trn_tbl_invoice.vendor_name
)

select
    {{ surrogate_key(['vendor_name']) }} as vendor_key,
    vendor_name,
    billing_currency,
    first_invoice_date,
    last_invoice_date,
    current_timestamp as dbt_run_timestamp
from vendor
