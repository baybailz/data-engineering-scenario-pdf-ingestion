-- Transform: one row per invoice, with every validation answered as a column.
-- The extraction already decided what was readable; this decides whether what
-- was read hangs together.
--
--   is_total_consistent  the printed total equals the sum of the item rows
--   has_due_date         a due date was printed and parsed
--   all_fields_cited     every field the model answered was found on the page
--                        it named, header rows and item rows alike
--   are_lines_complete   the model returned one cited entry for every item row
--                        the document structurally has. Without this a dropped
--                        row would look like a total that does not add up.
{{ config(unique_key='source_file') }}

with invoice as (
    select * from {{ ref('stg_invoice') }}
),

line_total as (
    select
        stg_invoice_line.source_file,
        count(*) as line_count,
        sum(stg_invoice_line.line_total) as line_total_sum
    from {{ ref('stg_invoice_line') }} as stg_invoice_line
    group by stg_invoice_line.source_file
),

citation as (
    select
        stg_citation.source_file,
        count(*) as field_count,
        sum(case when stg_citation.is_verified then 1 else 0 end) as verified_count,
        sum(case when stg_citation.is_line_field then 1 else 0 end) as line_field_count,
        sum(case
            when stg_citation.is_line_field and stg_citation.is_verified then 1 else 0
        end) as verified_line_field_count
    from {{ ref('stg_citation') }} as stg_citation
    group by stg_citation.source_file
),

joined as (
    select
        invoice.source_file,
        invoice.invoice_number,
        invoice.vendor_name,
        invoice.invoice_date,
        invoice.due_date,
        invoice.currency,
        invoice.total_amount,
        invoice.page_count,
        invoice.expected_line_count,
        invoice.model_name,
        invoice.extract_seconds,
        invoice.tokens_per_second,
        coalesce(line_total.line_count, 0) as line_count,
        coalesce(line_total.line_total_sum, 0) as line_total_sum,
        coalesce(citation.field_count, 0) as field_count,
        coalesce(citation.verified_count, 0) as verified_field_count,
        coalesce(citation.line_field_count, 0) as line_field_count,
        coalesce(citation.verified_line_field_count, 0) as verified_line_field_count
    from invoice
    left join line_total on invoice.source_file = line_total.source_file
    left join citation on invoice.source_file = citation.source_file
)

select
    source_file,
    invoice_number,
    vendor_name,
    invoice_date,
    due_date,
    currency,
    total_amount,
    line_count,
    line_total_sum,
    field_count,
    verified_field_count,
    page_count,
    expected_line_count,
    model_name,
    extract_seconds,
    tokens_per_second,
    abs(total_amount - line_total_sum) <= 0.01 as is_total_consistent,
    due_date is not null as has_due_date,
    field_count = verified_field_count as all_fields_cited,
    line_count = expected_line_count
    and line_field_count = verified_line_field_count as are_lines_complete
from joined
