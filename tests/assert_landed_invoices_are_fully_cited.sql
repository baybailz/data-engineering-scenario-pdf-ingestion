-- Nothing lands on an uncited required field. Every invoice in fact_invoice
-- must carry a verified citation for each of the five fields that decide
-- whether it can be paid, or the extraction should have quarantined it.
with required_field as (
    select unnest(['invoice_number', 'vendor_name', 'invoice_date', 'currency', 'total'])
        as field
),

expected as (
    select
        fact_invoice.source_file,
        required_field.field
    from {{ ref('fact_invoice') }} as fact_invoice
    cross join required_field
),

verified as (
    select
        dim_field_citation.source_file,
        dim_field_citation.field
    from {{ ref('dim_field_citation') }} as dim_field_citation
    where dim_field_citation.is_verified
)

select
    expected.source_file,
    expected.field
from expected
left join verified
    on
        expected.source_file = verified.source_file
        and expected.field = verified.field
where verified.field is null
