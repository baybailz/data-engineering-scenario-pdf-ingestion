"""A standalone invoice reader: PDFs in, verified rows out.

    extract    pdfplumber page text + a local LLM, one record per document
    verify     every value has to be found on the page it was quoted from
    publish    the records become CSV files any system can load
    scorecard  the CSVs measured against golden/invoices.json

Nothing here needs a database. `extract` is the only part that needs a model,
and it is the only part the tests stub out.
"""

__all__ = ["extract", "verify", "publish", "scorecard"]
