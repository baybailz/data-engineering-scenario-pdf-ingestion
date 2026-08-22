"""The check. Nothing the model says is kept unless the page proves it.

The model returns a value, a page number and a quote for every field. This
module answers three questions about that, in order:

    1. Is the quote actually printed on the page the model named?
    2. Does the value appear inside its own quote, and parse to its type?
    3. Does the invoice hang together: five required fields present, one item
       row for every row the document structurally has, printed total equal to
       the sum of those rows?

A field that fails 1 or 2 is nulled and flagged. An invoice that fails 3 on a
required field is quarantined with the field, the reason and the quote that
lost it. No model call happens here, which is why the tests can cover it
without one.
"""

import re
from datetime import datetime

HEADER_FIELDS = ["invoice_number", "vendor_name", "invoice_date", "due_date",
                 "currency", "total"]
REQUIRED_FIELDS = ["invoice_number", "vendor_name", "invoice_date", "currency", "total"]
LINE_COLUMNS = ("description", "qty", "unit_price", "line_total")
CURRENCIES = {"USD", "EUR", "GBP"}
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y"]
DATE_FIELDS = ("invoice_date", "due_date")
NUMBER_FIELDS = ("total", "qty", "unit_price", "line_total")

NUMBER_RE = re.compile(r"-?\d[\d,]*\.?\d*")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2} [A-Za-z]{3,9} \d{4}")
ITEM_ROW_RE = re.compile(
    r"^\S.*?\s\d[\d,]*(?:\.\d+)?\s+[\d,]+\.\d{2}\s+[\d,]+\.\d{2}\s*$")


def flat(text: str) -> str:
    """Whitespace-normalized text. A PDF has no line breaks, only glyph
    positions, so where pdfplumber puts a newline is an artefact; every other
    character has to match."""
    return re.sub(r"\s+", " ", text).strip()


def page_of(value) -> int | None:
    """The page number the model named, as an integer. It arrives as 2 or "2"."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def unwrapped(quote: str) -> str:
    """A quote the model handed back inside its own quotation marks. The marks
    are a delimiter, not content, so they come off before the check; nothing
    else about the text is touched."""
    text = quote.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'`":
        return text[1:-1]
    return text


def cited(pages: list[str], page, quote) -> bool:
    """The citation check: the quote has to be on the page the model named."""
    number = page_of(page)
    return (number is not None and 1 <= number <= len(pages)
            and isinstance(quote, str) and quote.strip() != ""
            and flat(unwrapped(quote)) in flat(pages[number - 1]))


def as_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return round(float(value), 2)
    if isinstance(value, str):
        cleaned = re.sub(r"[^0-9.\-]", "", value.replace(",", ""))
        try:
            return round(float(cleaned), 2)
        except ValueError:
            return None
    return None


def as_date(value):
    """Slashed dates are DD/MM/YYYY: that is the vendor contract, not a guess."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def as_currency(value):
    code = str(value or "").strip().upper()
    return code if code in CURRENCIES else None


def supported(field: str, value, quote: str):
    """The second half of the citation check: the value has to be in its own
    quote, not merely near it. The model likes to helpfully reformat a date it
    read, so a date is taken from the quoted text whenever the model's version
    is not printed there."""
    text = flat(str(value)) if value is not None else ""
    quoted = flat(unwrapped(quote))
    if field in DATE_FIELDS:
        if text and text in quoted:
            return as_date(text)
        printed = [d for d in DATE_RE.findall(quoted) if as_date(d)]
        return as_date(printed[0]) if len(printed) == 1 else None
    if field in NUMBER_FIELDS:
        number = as_number(value)
        printed = {as_number(token) for token in NUMBER_RE.findall(quoted)}
        return number if number is not None and number in printed else None
    if field == "currency":
        code = as_currency(value)
        return code if code and code in quoted.upper() else None
    return text if text and text.lower() in quoted.lower() else None


def row_census(pages: list[str]) -> int:
    """How many item rows the document appears to hold: lines ending in a
    quantity and two money columns. It reads no values, it only says how many
    rows the model has to account for, which is what catches a silently
    truncated answer."""
    return sum(1 for page in pages for line in page.split("\n")
               if ITEM_ROW_RE.match(line.strip()))


def verified_count(citations: list[dict]) -> int:
    return sum(1 for citation in citations if citation["verified"])


def check_header(pages: list[str], answer: dict) -> tuple[dict, list[dict]]:
    """One header answer, checked field by field. Returns the values that
    survived and one citation row per field."""
    citations, values = [], {}
    for field in HEADER_FIELDS:
        raw = answer.get(field) if isinstance(answer.get(field), dict) else {}
        ok = cited(pages, raw.get("page"), raw.get("quote"))
        value = supported(field, raw.get("value"), raw.get("quote") or "") if ok else None
        citations.append({"field": field, "value": raw.get("value"),
                          "page": page_of(raw.get("page")), "quote": raw.get("quote") or "",
                          "quote_found": ok, "verified": ok and value is not None})
        values[field] = value
    return values, citations


def check_lines(pages: list[str], answer: dict) -> tuple[list[dict], list[dict]]:
    """One item-table answer, checked row by row. A row counts as complete only
    when its quote is on the named page and all four columns are in it."""
    rows, citations = [], []
    returned = answer.get("lines")
    for num, raw in enumerate(returned if isinstance(returned, list) else [], start=1):
        if not isinstance(raw, dict):
            continue
        quote = raw.get("quote") or ""
        ok = cited(pages, raw.get("page"), quote)
        row = {"line_num": num,
               **{column: supported(column, raw.get(column), quote) if ok else None
                  for column in LINE_COLUMNS}}
        complete = ok and all(row[column] is not None for column in LINE_COLUMNS)
        rows.append(row)
        for column in LINE_COLUMNS:
            citations.append({"field": f"line.{num}.{column}", "value": raw.get(column),
                              "page": page_of(raw.get("page")), "quote": quote,
                              "quote_found": ok, "verified": complete})
    return rows, citations


def why(field: str, citations: list[dict]) -> dict:
    """Why a required field is missing: no text at all, a quote that is not on
    the page the model named, or a cited quote holding no usable value."""
    for citation in citations:
        if citation["field"] != field:
            continue
        if not citation["quote"]:
            return {"reason": "field_not_found",
                    "detail": "the model found no text for this field"}
        if not citation["quote_found"]:
            return {"reason": "field_not_cited",
                    "detail": f'quote is not on page {citation["page"]}: '
                              f'"{citation["quote"]}"'[:160]}
        return {"reason": "field_not_readable",
                "detail": f'cited, but "{citation["value"]}" is not a usable '
                          f'{field}'[:160]}
    return {"reason": "field_not_found", "detail": "field missing from the answer"}


def judge(pages: list[str], header: dict, lines: list[dict],
          citations: list[dict]) -> dict:
    """The invoice-level verdict: the sum of the item rows, the flags, and the
    quarantine record when a required field did not survive the check."""
    line_citations = [c for c in citations if c["field"].startswith("line.")]
    line_sum = round(sum(row["line_total"] for row in lines
                         if row["line_total"] is not None), 2)
    expected_lines = row_census(pages)
    lines_complete = (len(lines) == expected_lines and bool(lines)
                      and all(c["verified"] for c in line_citations))

    flags = []
    if not lines_complete:
        flags.append("lines_incomplete")
    elif header.get("total") is not None and abs(header["total"] - line_sum) > 0.01:
        # Only meaningful once every line is cited: an uncited row is a hole in
        # the sum, not evidence that the printed total is wrong.
        flags.append("total_mismatch")

    quarantine = None
    for field in REQUIRED_FIELDS:
        if header.get(field) is None:
            quarantine = {"field": field, **why(field, citations)}
            break

    return {"line_sum": line_sum, "expected_lines": expected_lines,
            "lines_complete": lines_complete, "flags": flags,
            "quarantine": quarantine}
