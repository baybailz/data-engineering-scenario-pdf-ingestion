-- An invoice whose printed total does not equal the sum of its item rows is
-- allowed, but only if it says so. The flag and the arithmetic have to agree,
-- in both directions, or the payables report is lying about which numbers
-- were checked.
select
    fact_invoice.source_file,
    fact_invoice.total_amount,
    fact_invoice.line_total_sum,
    fact_invoice.is_total_consistent
from {{ ref('fact_invoice') }} as fact_invoice
where
    fact_invoice.is_total_consistent
    is distinct from (abs(fact_invoice.total_amount - fact_invoice.line_total_sum) <= 0.01)
