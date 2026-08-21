-- Datamart: what accounts payable reads. Open totals per vendor, bucketed by
-- how close the due date is, with the count of invoices carrying a validation
-- flag so nobody pays one without seeing it. A total that does not match its
-- item rows only counts as a mismatch when every item row was read; otherwise
-- the sum has a hole in it and the invoice is reported as an incomplete read.
with invoice as (
    select * from {{ ref('fact_invoice') }}
),

vendor as (
    select * from {{ ref('dim_vendor') }}
),

bucketed as (
    select
        invoice.vendor_key,
        invoice.currency,
        invoice.total_amount,
        invoice.is_total_consistent,
        invoice.all_fields_cited,
        invoice.are_lines_complete,
        case
            when invoice.due_date is null then 'no due date'
            when invoice.due_date < current_date then 'overdue'
            when invoice.due_date <= current_date + 30 then 'due within 30 days'
            else 'due later'
        end as due_bucket
    from invoice
),

joined as (
    select
        vendor.vendor_key,
        vendor.vendor_name,
        bucketed.currency,
        bucketed.due_bucket,
        bucketed.total_amount,
        bucketed.is_total_consistent,
        bucketed.all_fields_cited,
        bucketed.are_lines_complete
    from bucketed
    inner join vendor on bucketed.vendor_key = vendor.vendor_key
)

select
    vendor_key,
    vendor_name,
    currency,
    due_bucket,
    count(*) as invoice_count,
    sum(total_amount) as open_total,
    sum(case
        when are_lines_complete and not is_total_consistent then 1 else 0
    end) as total_mismatch_count,
    sum(case when not are_lines_complete then 1 else 0 end) as incomplete_read_count,
    sum(case when not all_fields_cited then 1 else 0 end) as uncited_field_count,
    current_timestamp as dbt_run_timestamp
from joined
group by vendor_key, vendor_name, currency, due_bucket
order by vendor_name, due_bucket
