#!/usr/bin/env python3
"""The ingest step: turn the next invoice PDF into landing rows dbt can read.

  incoming/inv_00N.pdf
    -> pdfplumber: the text of every page, with its page number
    -> a local LLM (Ollama, qwen2.5:3b): JSON with a page and a quote per field
    -> Python: every quote must literally occur on the page the model named,
       every value must parse, the total must equal the sum of the lines
    -> seeds/invoice_*.csv, or seeds/invoice_quarantine.csv with a reason

The model is a parser, not a source of truth. Nothing it says is kept unless
the quote behind it is found in the page text, so a hallucinated field lands
as null and flagged rather than as a number in the payables report.

One extraction per document is written to state/extracted/<file>.json and the
seeds are rebuilt from every extraction so far, which is what makes a re-run
safe: the seeds are a pure function of the state directory.

  --action load_next   extract the next PDF in the queue (default)
  --action reset       clear the queue, the extractions, and the seeds

Env: OLLAMA_URL (default http://localhost:11434), OLLAMA_MODEL (qwen2.5:3b).
"""

import argparse
import csv
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parents[1]
INCOMING = ROOT / "incoming"
SEEDS = ROOT / "seeds"
STATE = ROOT / "state"
EXTRACTED = STATE / "extracted"
STATE_FILE = STATE / "loaded_files.json"

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")
TIMEOUT_S = int(os.environ.get("OLLAMA_TIMEOUT", "120"))
# A GitHub runner generates about eight times slower than a desktop CPU, so the
# retries are bounded by wall clock rather than by count: when the budget is
# gone the best attempt so far is the answer.
BUDGET_S = float(os.environ.get("EXTRACT_BUDGET_S", "90"))
# Output caps sized for the answers the schema allows: six header fields, and
# an item table of up to about ten rows. They bound the wall clock as much as
# the tokens, which is what keeps a dispatch inside three minutes.
HEADER_TOKENS = 500
LINES_TOKENS = 1100
# Greedy first. A retry at temperature 0 would repeat the same answer word for
# word, so each retry warms up instead: the citation check picks the winner.
TEMPERATURES = [0.0, 0.3, 0.6, 0.9]

HEADER_FIELDS = ["invoice_number", "vendor_name", "invoice_date", "due_date",
                 "currency", "total"]
REQUIRED_FIELDS = ["invoice_number", "vendor_name", "invoice_date", "currency", "total"]
LINE_COLUMNS = ("description", "qty", "unit_price", "line_total")
CURRENCIES = {"USD", "EUR", "GBP"}
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d %B %Y", "%b %d, %Y"]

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

# Ollama takes a JSON Schema in `format`, which fixes the shape of the answer at
# decode time. It says nothing about whether the content is true; that is what
# the citation check downstream is for.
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


# ---------- the model call ----------
def ollama_json(prompt: str, schema: dict, max_tokens: int, temperature: float) -> dict:
    """One completion, shaped by a JSON schema. Hard timeout, three tries on a
    transport error, and an empty answer rather than an exception when the model
    returns something that will not parse, so the caller can try again."""
    body = json.dumps({
        "model": OLLAMA_MODEL, "prompt": prompt, "format": schema, "stream": False,
        "options": {"temperature": temperature, "seed": 7, "num_predict": max_tokens,
                    "num_ctx": 6144},
    }).encode()
    req = urllib.request.Request(f"{OLLAMA_URL}/api/generate", body,
                                 {"Content-Type": "application/json"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                payload = json.load(resp)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            last = err
            time.sleep(1.5 * (attempt + 1))
            continue
        stats = {"eval_count": payload.get("eval_count", 0),
                 "eval_seconds": payload.get("eval_duration", 0) / 1e9}
        try:
            return {"data": json.loads(payload["response"]), **stats}
        except ValueError:
            return {"data": {}, **stats}
    raise RuntimeError(f"{OLLAMA_MODEL} at {OLLAMA_URL} did not answer: {last}")


# ---------- validation ----------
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
    if isinstance(value, (int, float)):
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


NUMBER_RE = re.compile(r"-?\d[\d,]*\.?\d*")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2} [A-Za-z]{3,9} \d{4}")
DATE_FIELDS = ("invoice_date", "due_date")
NUMBER_FIELDS = ("total", "qty", "unit_price", "line_total")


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


ITEM_ROW_RE = re.compile(
    r"^\S.*?\s\d[\d,]*(?:\.\d+)?\s+[\d,]+\.\d{2}\s+[\d,]+\.\d{2}\s*$")


def row_census(pages: list[str]) -> int:
    """How many item rows the document appears to hold: lines ending in a
    quantity and two money columns. It reads no values, it only says how many
    rows the model has to account for, which is what catches a silently
    truncated answer."""
    return sum(1 for page in pages for line in page.split("\n")
               if ITEM_ROW_RE.match(line.strip()))


def score(citations: list[dict]) -> int:
    return sum(1 for c in citations if c["verified"])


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
        by_field = answer["data"]
        citations, values = [], {}
        for field in HEADER_FIELDS:
            raw = by_field.get(field) if isinstance(by_field.get(field), dict) else {}
            ok = cited(pages, raw.get("page"), raw.get("quote"))
            value = supported(field, raw.get("value"), raw.get("quote") or "") if ok else None
            citations.append({"field": field, "value": raw.get("value"),
                              "page": page_of(raw.get("page")), "quote": raw.get("quote") or "",
                              "quote_found": ok, "verified": ok and value is not None})
            values[field] = value
        # Rank on the fields that decide whether the invoice can land at all,
        # then on the rest; a tie keeps the earlier, cooler attempt.
        rank = (sum(1 for f in REQUIRED_FIELDS if values[f] is not None), score(citations))
        if best_rank is None or rank > best_rank:
            best, best_rank = (values, citations), rank
        if score(citations) == len(HEADER_FIELDS) or time.time() > deadline:
            break
    return best[0], best[1], stats


def read_lines(pages: list[str], doc: str, deadline: float) -> tuple[list[dict], list[dict], dict]:
    """Ask for the item table; keep the attempt that cites the most rows and
    comes closest to the row census."""
    expected = row_census(pages)
    best, best_rank, stats = None, None, {"eval_count": 0, "eval_seconds": 0.0, "attempts": 0}
    for temperature in TEMPERATURES:
        answer = ollama_json(LINES_PROMPT.format(doc=doc), LINES_SCHEMA,
                             LINES_TOKENS, temperature)
        stats["eval_count"] += answer["eval_count"]
        stats["eval_seconds"] += answer["eval_seconds"]
        stats["attempts"] += 1
        rows, citations = [], []
        returned = answer["data"].get("lines")
        for num, raw in enumerate(returned if isinstance(returned, list) else [], start=1):
            if not isinstance(raw, dict):
                continue
            ok = cited(pages, raw.get("page"), raw.get("quote"))
            quote = raw.get("quote") or ""
            row = {"line_num": num, **{column: supported(column, raw.get(column), quote) if ok else None
                                       for column in LINE_COLUMNS}}
            complete = ok and all(row[column] is not None for column in LINE_COLUMNS)
            rows.append(row)
            for column in LINE_COLUMNS:
                citations.append({"field": f"line.{num}.{column}", "value": raw.get(column),
                                  "page": page_of(raw.get("page")), "quote": raw.get("quote") or "",
                                  "quote_found": ok, "verified": complete})
        rank = (-abs(len(rows) - expected), score(citations))
        if best_rank is None or rank > best_rank:
            best, best_rank = (rows, citations), rank
        if time.time() > deadline:
            break
        if len(rows) == expected and citations and score(citations) == len(citations):
            break
    return best[0], best[1], stats


def extract(name: str) -> dict:
    pdf_path = INCOMING / f"{name}.pdf"
    started = time.time()
    with pdfplumber.open(pdf_path) as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
    doc = "\n".join(f"=== PAGE {i} ===\n{text}" for i, text in enumerate(pages, 1))

    # The header decides whether the invoice can land at all, so it gets the
    # first third of the budget and the item table gets the rest.
    header, header_citations, header_stats = read_header(
        pages, doc, started + BUDGET_S * 0.35)
    lines, line_citations, line_stats = read_lines(pages, doc, started + BUDGET_S)
    citations = header_citations + line_citations

    line_sum = round(sum(row["line_total"] for row in lines
                         if row["line_total"] is not None), 2)
    expected_lines = row_census(pages)
    lines_complete = (len(lines) == expected_lines and bool(lines)
                      and all(c["verified"] for c in line_citations))
    flags = []
    if not lines_complete:
        flags.append("lines_incomplete")
    elif header["total"] is not None and abs(header["total"] - line_sum) > 0.01:
        # Only meaningful once every line is cited: an uncited row is a hole in
        # the sum, not evidence that the printed total is wrong.
        flags.append("total_mismatch")

    quarantine = None
    for field in REQUIRED_FIELDS:
        if header[field] is None:
            quarantine = {"field": field, **_why(field, citations)}
            break

    tokens = header_stats["eval_count"] + line_stats["eval_count"]
    seconds = header_stats["eval_seconds"] + line_stats["eval_seconds"]
    return {
        "source_file": name,
        "model_name": OLLAMA_MODEL,
        "pages": pages,
        "page_count": len(pages),
        "extract_seconds": round(time.time() - started, 1),
        "eval_tokens": tokens,
        "tokens_per_second": round(tokens / seconds, 1) if seconds else 0.0,
        "attempts": header_stats["attempts"] + line_stats["attempts"],
        "header": header,
        "lines": lines,
        "citations": citations,
        "line_sum": line_sum,
        "lines_complete": lines_complete,
        "expected_lines": expected_lines,
        "flags": flags,
        "quarantine": quarantine,
    }


def _why(field: str, citations: list[dict]) -> dict:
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


# ---------- seeds ----------
def write_csv(path: Path, header: list[str], rows: list[list]) -> int:
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return len(rows)


def rebuild_seeds(loaded: list[str]) -> dict:
    records = [json.loads((EXTRACTED / f"{name}.json").read_text())
               for name in loaded if (EXTRACTED / f"{name}.json").exists()]
    landed = [r for r in records if r["quarantine"] is None]

    invoices = [[r["source_file"], r["header"]["invoice_number"], r["header"]["vendor_name"],
                 r["header"]["invoice_date"], r["header"]["due_date"] or "",
                 r["header"]["currency"], f'{r["header"]["total"]:.2f}',
                 r["page_count"], r["expected_lines"], r["model_name"],
                 r["extract_seconds"], r["tokens_per_second"]] for r in landed]
    lines = [[r["source_file"], row["line_num"], row["description"] or "",
              "" if row["qty"] is None else row["qty"],
              "" if row["unit_price"] is None else row["unit_price"],
              "" if row["line_total"] is None else row["line_total"]]
             for r in landed for row in r["lines"]]
    citations = [[r["source_file"], c["field"],
                  "" if c["value"] is None else str(c["value"])[:120],
                  "" if c["page"] is None else c["page"],
                  (c["quote"] or "").replace("\n", " ⏎ ")[:160],
                  "true" if c["verified"] else "false"]
                 for r in records for c in r["citations"]]
    quarantined = [[r["source_file"], r["quarantine"]["reason"], r["quarantine"]["field"],
                    r["quarantine"]["detail"], r["model_name"]]
                   for r in records if r["quarantine"]]

    counts = {
        "invoice_landing": write_csv(
            SEEDS / "invoice_landing.csv",
            ["source_file", "invoice_number", "vendor_name", "invoice_date", "due_date",
             "currency", "total_amount", "page_count", "expected_line_count",
             "model_name", "extract_seconds", "tokens_per_second"], invoices),
        "invoice_line_landing": write_csv(
            SEEDS / "invoice_line_landing.csv",
            ["source_file", "line_num", "description", "qty", "unit_price", "line_total"],
            lines),
        "invoice_field_citation": write_csv(
            SEEDS / "invoice_field_citation.csv",
            ["source_file", "field", "field_value", "page_number", "quote", "verified"],
            citations),
        "invoice_quarantine": write_csv(
            SEEDS / "invoice_quarantine.csv",
            ["source_file", "reason", "field", "detail", "model_name"], quarantined),
    }
    return counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", default="load_next", choices=["load_next", "reset"])
    args = parser.parse_args()

    loaded = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else []
    EXTRACTED.mkdir(parents=True, exist_ok=True)

    if args.action == "reset":
        loaded = []
        shutil.rmtree(EXTRACTED)
        EXTRACTED.mkdir(parents=True)
        print("[reset] queue, extractions and seeds cleared")
    else:
        queue = [p.stem for p in sorted(INCOMING.glob("*.pdf")) if p.stem not in loaded]
        if not queue:
            print("[pickup] every invoice is already extracted")
        else:
            name = queue[0]
            print(f"[pickup] {name}.pdf")
            record = extract(name)
            (EXTRACTED / f"{name}.json").write_text(json.dumps(record, indent=1) + "\n")
            verified = sum(1 for c in record["citations"] if c["verified"])
            print(f"[extract] {record['model_name']} · {record['extract_seconds']}s · "
                  f"{record['tokens_per_second']} tok/s · {record['attempts']} call(s)")
            print(f"[cite] {verified}/{len(record['citations'])} fields verified against "
                  f"{record['page_count']} page(s)")
            for flag in record["flags"]:
                print(f"[flag] {flag}")
            if record["quarantine"]:
                print(f"[quarantine] {record['quarantine']['field']} · "
                      f"{record['quarantine']['reason']} · "
                      f"{record['quarantine']['detail']}")
            else:
                print(f"[landed] {record['header']['invoice_number']} · "
                      f"{record['header']['currency']} {record['header']['total']:.2f}")
            loaded.append(name)

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(loaded, indent=2) + "\n")
    for seed, count in rebuild_seeds(loaded).items():
        print(f"[seed] {seed} · {count} rows")


if __name__ == "__main__":
    main()
