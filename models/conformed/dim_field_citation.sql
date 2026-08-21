-- Conformed: the audit trail. One row per field the model answered, with the
-- page it named and the text it quoted, so any number in the payables report
-- can be traced back to a line of a PDF.
{{ config(unique_key='citation_key') }}

with citation as (
    select * from {{ ref('stg_citation') }}
)

select
    {{ surrogate_key(['source_file', 'field']) }} as citation_key,
    {{ surrogate_key(['source_file']) }} as invoice_key,
    source_file,
    field,
    field_value,
    page_number,
    quote,
    is_verified,
    is_line_field,
    current_timestamp as dbt_run_timestamp
from citation
