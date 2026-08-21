-- Stage over the item rows. invoice_line_key is the grain: one document,
-- one printed row.
with source as (
    select * from {{ ref('invoice_line_landing') }}
)

select
    source_file || ':' || cast(line_num as varchar) as line_reference,
    source_file,
    line_num,
    description,
    qty,
    unit_price,
    line_total
from source
