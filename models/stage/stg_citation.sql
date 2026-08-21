-- Stage over the citations. One row per field the model answered: the page it
-- named, the text it quoted, and whether that text was found on that page.
with source as (
    select * from {{ ref('invoice_field_citation') }}
)

select
    source_file || ':' || field as citation_reference,
    source_file,
    field,
    field_value,
    page_number,
    quote,
    verified as is_verified,
    field like 'line.%' as is_line_field
from source
