"""Scenario hooks for export_json.py.

summary(con, ctx)           headline numbers for the page
history(con, ctx)           one cell per pipeline step, for the run log
next_file_preview(ctx)      the PDF waiting in the queue, page 1 as text
extra(ctx)                  scorecard.json: extracted values against the golden set

The scorecard is the honest part. golden/invoices.json holds the true value of
every field of every invoice, written by the same script that drew the PDFs, so
field accuracy, citation rate and quarantine precision are measured rather than
claimed.
"""

import json
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parents[1]
EXTRACTED = ROOT / "state" / "extracted"
GOLDEN = ROOT / "golden" / "invoices.json"
INCOMING = ROOT / "incoming"

HEADER_FIELDS = ["invoice_number", "vendor_name", "invoice_date", "due_date",
                 "currency", "total"]
LINE_COLUMNS = ["description", "qty", "unit_price", "line_total"]


def _same(field: str, extracted, truth) -> bool:
    if extracted is None or truth is None:
        return extracted is None and truth is None
    if isinstance(truth, (int, float)):
        try:
            return abs(float(extracted) - float(truth)) <= 0.01
        except (TypeError, ValueError):
            return False
    return str(extracted).strip().lower() == str(truth).strip().lower()


def _records() -> list[dict]:
    if not EXTRACTED.exists():
        return []
    return [json.loads(path.read_text()) for path in sorted(EXTRACTED.glob("*.json"))]


def scorecard() -> dict:
    """Every processed invoice, scored against the golden set."""
    truth = {row["source_file"]: row for row in json.loads(GOLDEN.read_text())}
    tally = {field: [0, 0] for field in HEADER_FIELDS + LINE_COLUMNS}
    rows, cited, citations = [], 0, 0
    quarantined = correct_quarantine = expected_quarantine = 0

    for record in _records():
        gold = truth.get(record["source_file"])
        if gold is None:
            continue
        right = total = 0
        for field in HEADER_FIELDS:
            hit = _same(field, record["header"].get(field), gold[field])
            tally[field][0] += int(hit)
            tally[field][1] += 1
            right += int(hit)
            total += 1
        golden_lines = {line["line_num"]: line for line in gold["lines"]}
        for line in record["lines"]:
            golden_line = golden_lines.get(line["line_num"])
            for column in LINE_COLUMNS:
                hit = golden_line is not None and _same(column, line[column],
                                                        golden_line[column])
                tally[column][0] += int(hit)
                tally[column][1] += 1
                right += int(hit)
                total += 1
        cited += sum(1 for c in record["citations"] if c["verified"])
        citations += len(record["citations"])

        status = "quarantined" if record["quarantine"] else "landed"
        quarantined += int(status == "quarantined")
        expected_quarantine += int(gold["expect_status"] == "quarantined")
        correct_quarantine += int(status == "quarantined"
                                  and gold["expect_status"] == "quarantined")
        rows.append({
            "source_file": record["source_file"],
            "pages": record["page_count"],
            "status": status,
            "expected_status": gold["expect_status"],
            "fields_correct": right,
            "fields_total": total,
            "field_accuracy": round(right / total, 3) if total else 0.0,
            "citations_verified": sum(1 for c in record["citations"] if c["verified"]),
            "citations": len(record["citations"]),
            "extract_seconds": record["extract_seconds"],
            "tokens_per_second": record["tokens_per_second"],
        })

    fields = [{"field": field, "correct": hit, "total": seen,
               "accuracy": round(hit / seen, 3) if seen else 0.0}
              for field, (hit, seen) in tally.items() if seen]
    right = sum(f["correct"] for f in fields)
    seen = sum(f["total"] for f in fields)
    return {
        "model": next((r["model_name"] for r in _records()), None),
        "invoices_scored": len(rows),
        "fields": fields,
        "field_accuracy": round(right / seen, 3) if seen else 0.0,
        "fields_correct": right,
        "fields_scored": seen,
        "citations_verified": cited,
        "citations": citations,
        "citation_verified_rate": round(cited / citations, 3) if citations else 0.0,
        "quarantined": quarantined,
        "quarantine_correct": correct_quarantine,
        "quarantine_expected": expected_quarantine,
        "quarantine_precision": round(correct_quarantine / quarantined, 3)
        if quarantined else None,
        "quarantine_recall": round(correct_quarantine / expected_quarantine, 3)
        if expected_quarantine else None,
        "rows": rows,
    }


def summary(con, ctx) -> dict:
    read = con.execute("select count(*) from main.dim_invoice_status").fetchone()[0]
    landed = con.execute(
        "select count(*) from main.dim_invoice_status where status = 'landed'"
    ).fetchone()[0]
    verified, fields = con.execute(
        "select sum(case when is_verified then 1 else 0 end), count(*) "
        "from main.dim_field_citation").fetchone()
    flagged = con.execute(
        "select count(*) from main.fact_invoice where not is_total_consistent"
    ).fetchone()[0]
    card = scorecard()
    return {
        "invoices_read": read,
        "invoices_landed": landed,
        "invoices_quarantined": read - landed,
        "fields_cited": int(verified or 0),
        "fields_extracted": fields,
        "totals_flagged": flagged,
        "field_accuracy": card["field_accuracy"],
        "citation_verified_rate": card["citation_verified_rate"],
        "model": card["model"],
    }


def history(con, ctx) -> dict:
    last = ctx["loaded"][-1] if ctx["action"] != "reset" and ctx["loaded"] else None
    dbt = (f"dbt build --select {ctx['cfg']['dbt_select']} · PASS={ctx['passed']}"
           if ctx["passed"] else "—")
    if ctx["action"] == "reset":
        return {"python": "reset · queue and extractions cleared", "dbt": dbt,
                "out": "every table empty", "loaded_file": None}
    if last is None:
        return {"python": "every invoice is already extracted", "dbt": dbt,
                "out": "—", "loaded_file": None}

    record = json.loads((EXTRACTED / f"{last}.json").read_text())
    cited = sum(1 for c in record["citations"] if c["verified"])
    python = (f"{last}.pdf · {record['model_name']} · {record['extract_seconds']}s · "
              f"{record['tokens_per_second']} tok/s")
    notes = [f"{len(record['citations'])} fields", f"{cited} cited"]
    if record["quarantine"]:
        notes.append(f"{record['quarantine']['field']} "
                     f"{record['quarantine']['reason'].replace('field_not_', 'not ')}")
        notes.append("quarantined")
    else:
        if "total_mismatch" in record["flags"]:
            notes.append("total mismatch flagged")
        if "lines_incomplete" in record["flags"]:
            notes.append("item rows incomplete")
        notes.append("landed")
    return {"python": python, "dbt": dbt, "out": " · ".join(notes),
            "loaded_file": last}


def next_file_preview(ctx) -> dict:
    """The PDF at the head of the queue, as the text pdfplumber reads off it."""
    name = ctx["next_file"]
    if not name:
        return {"name": None, "rows": [], "pages": []}
    with pdfplumber.open(INCOMING / f"{name}.pdf") as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
    return {"name": f"{name}.pdf", "rows": [], "pages": pages}


def example(ctx) -> dict:
    """One extracted invoice in full, for the walkthrough slide: the page text
    pdfplumber produced and every field the model returned against it. Prefer an
    invoice that shows both outcomes, a verified quote and an unverified one."""
    records = [r for r in _records() if r["source_file"] in ctx["loaded"]]
    if not records:
        return {}
    mixed = [r for r in records
             if any(c["verified"] for c in r["citations"])
             and not all(c["verified"] for c in r["citations"])]
    multipage = [r for r in mixed if r["page_count"] > 1]
    record = (multipage or mixed or records)[0]
    return {
        "source_file": record["source_file"],
        "model": record["model_name"],
        "pages": record["pages"],
        "page_count": record["page_count"],
        "extract_seconds": record["extract_seconds"],
        "tokens_per_second": record["tokens_per_second"],
        "status": "quarantined" if record["quarantine"] else "landed",
        "citations": record["citations"],
    }


def prompts(ctx) -> dict:
    """The two prompts exactly as scripts/run.py sends them, so the slide can
    never drift from what actually ran."""
    source = (ROOT / "scripts" / "run.py").read_text()
    out = {}
    for name in ("HEADER_PROMPT", "LINES_PROMPT"):
        body = source.split(f'{name} = """', 1)[1].split('"""', 1)[0]
        out[name.lower()] = body.replace("{{", "{").replace("}}", "}")
    return out


def extra(ctx) -> dict:
    return {"scorecard.json": scorecard(),
            "example.json": example(ctx),
            "prompts.json": prompts(ctx)}
