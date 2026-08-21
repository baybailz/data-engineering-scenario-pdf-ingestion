-- Conformed: what happened to every PDF that was read. Landed, or quarantined
-- with the field that failed and the reason it failed.
{{ config(unique_key='invoice_status_key') }}

with landed as (
    select
        trn_tbl_invoice.source_file,
        'landed' as status,
        cast(null as varchar) as reason,
        cast(null as varchar) as failed_field,
        cast(null as varchar) as detail
    from {{ ref('trn_tbl_invoice') }} as trn_tbl_invoice
),

quarantined as (
    select
        stg_invoice_quarantine.source_file,
        'quarantined' as status,
        stg_invoice_quarantine.reason,
        stg_invoice_quarantine.failed_field,
        stg_invoice_quarantine.detail
    from {{ ref('stg_invoice_quarantine') }} as stg_invoice_quarantine
),

unioned as (
    select * from landed
    union all
    select * from quarantined
)

select
    {{ surrogate_key(['source_file']) }} as invoice_status_key,
    source_file,
    status,
    reason,
    failed_field,
    detail,
    current_timestamp as dbt_run_timestamp
from unioned
