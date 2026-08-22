"""Read one invoice PDF with a local LLM.

    incoming/inv_00N.pdf
      -> pdfplumber: the text of every page, with its page number
      -> Ollama (qwen2.5:3b by default): JSON with a page and a quote per field
      -> verify.py: the quote has to be on that page, the value inside the quote

The model is a parser, not a source of truth. Two calls per document, one for
the six header fields and one for the item table, both shaped by a JSON schema
at decode time. The schema fixes the shape of the answer and says nothing about
whether it is true; that is what the check downstream is for.

Retries are bounded by a wall clock rather than a count, because a free CI
runner generates about seven times slower than a desktop CPU. When the budget
is gone the attempt that cited the most is the answer.

Env: OLLAMA_URL (default http://localhost:11434), OLLAMA_MODEL (qwen2.5:3b),
OLLAMA_TIMEOUT (seconds per call), EXTRACT_BUDGET_S (seconds per document).
"""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import pdfplumber

from . import verify
from .verify import HEADER_FIELDS, REQUIRED_FIELDS

# Output caps sized for the answers the schema allows: six header fields, and
# an item table of up to about ten rows. They bound the wall clock as much as
# the tokens, which is what keeps a dispatch short. Measured, not guessed: the
# longest item table in incoming/ costs 1266 tokens, and a cap under that
# truncates the JSON mid-string, which parses as nothing at all.
HEADER_TOKENS = 500
LINES_TOKENS = 1500
# Greedy first. A retry at temperature 0 would repeat the same answer word for
# word, so each retry warms up instead: the citation check picks the winner.
TEMPERATURES = [0.0, 0.3, 0.6, 0.9]

HEADER_PROMPT = """Read this vendor invoice and return JSON. Nothing else.

{doc}

Return one object with these six keys: invoice_number, vendor_name, invoice_date,
due_date, currency, total. Each key holds

  {{"value":"<the value alone>","page":<the PAGE number it is printed on>,
   "quote":"<the line holding it, copied out of the page text above>"}}

Rules:
- quote is never empty. It is a line of the page text above, copied character
  for character. Do not retype it and do not tidy it up.
- The value must appear inside its own quote.
- Read the PAGE marker standing above the line; a later page is a later number.
- value carries the value alone: no label, no currency symbol, no thousands
  separator. Keep the decimal point where it is printed: 0.42 is 0.42, never 42.
- Dates exactly as printed, in the invoice's own format.
- A field that is printed nowhere gets "value":"", "page":0, "quote":"".
"""

LINES_PROMPT = """Read the item table of this vendor invoice and return JSON. Nothing else.

{doc}

The item rows are the rows between the column header row and the total row.
Return {{"lines":[...]}} with one entry per item row, in printed order:

{{"lines":[
 {{"description":"<the item text of row 1>","qty":<number>,"unit_price":<number>,
  "line_total":<number>,"page":<the PAGE number row 1 is printed on>,
  "quote":"<the whole of row 1, copied out of the page text above>"}},
 {{"description":"<the item text of row 2>", ... ,"quote":"<the whole of row 2>"}},
 ... one entry for every remaining item row ...
]}}

Rules:
- Count the item rows first and return exactly that many entries. Three item
  rows means three entries, six means six. Never stop early.
- quote is never empty. It is a row of the page text above, copied character
  for character, with its description and all of its numbers.
- Read the PAGE marker standing above the row; a later page is a later number.
- Numbers are numbers: no currency symbol, no thousands separator. Keep the
  decimal point where it is printed: 0.42 is 0.42, never 42.
"""

HEADER_SCHEMA = {
    "type": "object", "required": HEADER_FIELDS,
    "properties": {field: {
        "type": "object", "required": ["value", "page", "quote"],
        "properties": {"value": {"type": "string"}, "page": {"type": "integer"},
                       "quote": {"type": "string"}}} for field in HEADER_FIELDS},
}
LINES_SCHEMA = {
    "type": "object", "required": ["lines"],
    "properties": {"lines": {"type": "array", "items": {
        "type": "object",
        "required": ["description", "qty", "unit_price", "line_total", "page", "quote"],
        "properties": {"description": {"type": "string"}, "qty": {"type": "number"},
                       "unit_price": {"type": "number"}, "line_total": {"type": "number"},
                       "page": {"type": "integer"}, "quote": {"type": "string"}}}}},
}


def settings() -> dict:
    """Read at call time, not at import time, so a test can set the env."""
    return {
        "url": os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        "model": os.environ.get("OLLAMA_MODEL", "qwen2.5:3b"),
        "timeout": int(os.environ.get("OLLAMA_TIMEOUT", "120")),
        "budget": float(os.environ.get("EXTRACT_BUDGET_S", "90")),
    }


def ollama_json(prompt: str, schema: dict, max_tokens: int, temperature: float) -> dict:
    """One completion, shaped by a JSON schema. Hard timeout, three tries on a
    transport error, and an empty answer rather than an exception when the model
    returns something that will not parse, so the caller can try again."""
    cfg = settings()
    body = json.dumps({
        "model": cfg["model"], "prompt": prompt, "format": schema, "stream": False,
        "options": {"temperature": temperature, "seed": 7, "num_predict": max_tokens,
                    "num_ctx": 6144},
    }).encode()
    request = urllib.request.Request(f'{cfg["url"]}/api/generate', body,
                                     {"Content-Type": "application/json"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=cfg["timeout"]) as response:
                payload = json.load(response)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            last = err
            time.sleep(1.5 * (attempt + 1))
            continue
        stats = {"eval_count": payload.get("eval_count", 0),
                 "eval_seconds": payload.get("eval_duration", 0) / 1e9}
        try:
            return {"data": json.loads(payload["response"]), **stats}
        except (ValueError, KeyError):
            return {"data": {}, **stats}
    raise RuntimeError(f'{cfg["model"]} at {cfg["url"]} did not answer: {last}')


def page_text(pdf_path: Path) -> list[str]:
    with pdfplumber.open(pdf_path) as pdf:
        return [page.extract_text() or "" for page in pdf.pages]


def as_document(pages: list[str]) -> str:
    """The page text as the model sees it: a page marker above each page, which
    is what makes a page number something it can read rather than guess."""
    return "\n".join(f"=== PAGE {i} ===\n{text}" for i, text in enumerate(pages, 1))


def read_header(pages: list[str], doc: str, deadline: float) -> tuple[dict, list[dict], dict]:
    """Ask for the six header fields; keep the attempt that cites the most."""
    best, best_rank = None, None
    stats = {"eval_count": 0, "eval_seconds": 0.0, "attempts": 0}
    for temperature in TEMPERATURES:
        answer = ollama_json(HEADER_PROMPT.format(doc=doc), HEADER_SCHEMA,
                             HEADER_TOKENS, temperature)
        stats["eval_count"] += answer["eval_count"]
        stats["eval_seconds"] += answer["eval_seconds"]
        stats["attempts"] += 1
        values, citations = verify.check_header(pages, answer["data"] or {})
        # Rank on the fields that decide whether the invoice can land at all,
        # then on the rest; a tie keeps the earlier, cooler attempt.
        rank = (sum(1 for f in REQUIRED_FIELDS if values[f] is not None),
                verify.verified_count(citations))
        if best_rank is None or rank > best_rank:
            best, best_rank = (values, citations), rank
        if verify.verified_count(citations) == len(HEADER_FIELDS) or time.time() > deadline:
            break
    return best[0], best[1], stats


def read_lines(pages: list[str], doc: str, deadline: float) -> tuple[list[dict], list[dict], dict]:
    """Ask for the item table; keep the attempt that cites the most rows and
    comes closest to the row census."""
    expected = verify.row_census(pages)
    best, best_rank = None, None
    stats = {"eval_count": 0, "eval_seconds": 0.0, "attempts": 0}
    for temperature in TEMPERATURES:
        answer = ollama_json(LINES_PROMPT.format(doc=doc), LINES_SCHEMA,
                             LINES_TOKENS, temperature)
        stats["eval_count"] += answer["eval_count"]
        stats["eval_seconds"] += answer["eval_seconds"]
        stats["attempts"] += 1
        rows, citations = verify.check_lines(pages, answer["data"] or {})
        rank = (-abs(len(rows) - expected), verify.verified_count(citations))
        if best_rank is None or rank > best_rank:
            best, best_rank = (rows, citations), rank
        if time.time() > deadline:
            break
        if (len(rows) == expected and citations
                and verify.verified_count(citations) == len(citations)):
            break
    return best[0], best[1], stats


def extract(pdf_path: Path) -> dict:
    """One document, end to end: page text, two model calls, the check. The
    record it returns is everything downstream needs; nothing re-reads the PDF."""
    cfg = settings()
    started = time.time()
    pages = page_text(pdf_path)
    doc = as_document(pages)

    # The header decides whether the invoice can land at all, so it gets the
    # first third of the budget and the item table gets the rest.
    header, header_citations, header_stats = read_header(
        pages, doc, started + cfg["budget"] * 0.35)
    lines, line_citations, line_stats = read_lines(pages, doc, started + cfg["budget"])
    citations = header_citations + line_citations

    tokens = header_stats["eval_count"] + line_stats["eval_count"]
    seconds = header_stats["eval_seconds"] + line_stats["eval_seconds"]
    return {
        "source_file": pdf_path.stem,
        "model_name": cfg["model"],
        "pages": pages,
        "page_count": len(pages),
        "extract_seconds": round(time.time() - started, 1),
        "eval_tokens": tokens,
        "tokens_per_second": round(tokens / seconds, 1) if seconds else 0.0,
        "attempts": header_stats["attempts"] + line_stats["attempts"],
        "header": header,
        "lines": lines,
        "citations": citations,
        **verify.judge(pages, header, lines, citations),
    }
