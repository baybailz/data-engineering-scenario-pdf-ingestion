"""Write the outputs: five CSV files, rebuilt from state on every run.

    data/invoices.csv        one row per invoice that landed, with its flags
    data/invoice_lines.csv   one row per item row of a landed invoice
    data/citations.csv       every value the model returned, its page and quote
    data/quarantine.csv      the invoices that could not land, and why
    data/status.csv          landed or quarantined, one row per PDF read

These are the deliverable. A CSV loads into a ledger, a spreadsheet or a
warehouse without this project being involved, which is the point of shipping a
solution rather than a pipeline.

Every file is written from state/extracted/*.json, so the outputs are a pure
function of the state directory: re-running produces the same rows and never
appends to itself.
"""

import csv
import json
from pathlib import Path

FLOAT_COLUMNS = {"total_amount", "line_total_sum", "qty", "unit_price", "line_total",
                 "extract_seconds", "tokens_per_second"}
# Money is printed to the cent in the outputs, because that is how a ledger
# reads it. 241 and 241.00 are the same number and only one of them is a total.
MONEY_COLUMNS = {"total_amount", "line_total_sum", "unit_price", "line_total"}

INVOICE_COLUMNS = ["source_file", "invoice_number", "vendor_name", "invoice_date",
                   "due_date", "currency", "total_amount", "line_count",
                   "line_total_sum", "field_count", "verified_field_count",
                   "page_count", "expected_line_count", "is_total_consistent",
                   "has_due_date", "all_fields_cited", "are_lines_complete",
                   "model_name", "extract_seconds", "tokens_per_second"]
LINE_COLUMNS = ["source_file", "line_num", "description", "qty", "unit_price",
                "line_total"]
CITATION_COLUMNS = ["source_file", "field", "field_value", "page_number", "quote",
                    "is_verified", "is_line_field"]
QUARANTINE_COLUMNS = ["source_file", "reason", "failed_field", "detail", "model_name"]
STATUS_COLUMNS = ["source_file", "status", "reason", "failed_field", "detail"]


def cell(column: str, value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if column in MONEY_COLUMNS and isinstance(value, int | float):
        return f"{value:.2f}"
    return str(value)


def read_records(extracted: Path, order: list[str] | None = None) -> list[dict]:
    """Every extraction on disk, in the order the documents were read."""
    if not extracted.exists():
        return []
    names = order if order is not None else sorted(p.stem for p in extracted.glob("*.json"))
    return [json.loads((extracted / f"{name}.json").read_text())
            for name in names if (extracted / f"{name}.json").exists()]


def invoice_row(record: dict) -> dict:
    """The one row a landed invoice becomes, with every validation answered as a
    column: the printed total against the sum of the item rows, whether a due
    date was printed, whether every field was found on the page it cited, and
    whether the model returned a row for every row the document has."""
    header = record["header"]
    citations = record["citations"]
    line_citations = [c for c in citations if c["field"].startswith("line.")]
    total = header["total"]
    return {
        "source_file": record["source_file"],
        "invoice_number": header["invoice_number"],
        "vendor_name": header["vendor_name"],
        "invoice_date": header["invoice_date"],
        "due_date": header["due_date"],
        "currency": header["currency"],
        "total_amount": total,
        "line_count": len(record["lines"]),
        "line_total_sum": record["line_sum"],
        "field_count": len(citations),
        "verified_field_count": sum(1 for c in citations if c["verified"]),
        "page_count": record["page_count"],
        "expected_line_count": record["expected_lines"],
        "is_total_consistent": abs(total - record["line_sum"]) <= 0.01,
        "has_due_date": header["due_date"] is not None,
        "all_fields_cited": all(c["verified"] for c in citations),
        "are_lines_complete": (len(record["lines"]) == record["expected_lines"]
                               and bool(line_citations)
                               and all(c["verified"] for c in line_citations)),
        "model_name": record["model_name"],
        "extract_seconds": record["extract_seconds"],
        "tokens_per_second": record["tokens_per_second"],
    }


def tables(records: list[dict]) -> dict[str, list[dict]]:
    """The five outputs as rows, before they are written. Returned as dicts so
    the same shape feeds the CSV writer and the page's JSON."""
    landed = [r for r in records if r["quarantine"] is None]

    invoices = [invoice_row(record) for record in landed]
    lines = [{"source_file": record["source_file"], **row}
             for record in landed for row in record["lines"]]
    citations = [{"source_file": record["source_file"], "field": citation["field"],
                  "field_value": None if citation["value"] is None
                  else str(citation["value"])[:120],
                  "page_number": citation["page"],
                  "quote": (citation["quote"] or "").replace("\n", " ⏎ ")[:160],
                  "is_verified": citation["verified"],
                  "is_line_field": citation["field"].startswith("line.")}
                 for record in records for citation in record["citations"]]
    quarantine = [{"source_file": record["source_file"],
                   "reason": record["quarantine"]["reason"],
                   "failed_field": record["quarantine"]["field"],
                   "detail": record["quarantine"]["detail"],
                   "model_name": record["model_name"]}
                  for record in records if record["quarantine"]]
    status = [{"source_file": record["source_file"],
               "status": "quarantined" if record["quarantine"] else "landed",
               "reason": (record["quarantine"] or {}).get("reason"),
               "failed_field": (record["quarantine"] or {}).get("field"),
               "detail": (record["quarantine"] or {}).get("detail")}
              for record in records]

    return {"invoices": invoices, "invoice_lines": lines, "citations": citations,
            "quarantine": quarantine, "status": status}


COLUMNS = {"invoices": INVOICE_COLUMNS, "invoice_lines": LINE_COLUMNS,
           "citations": CITATION_COLUMNS, "quarantine": QUARANTINE_COLUMNS,
           "status": STATUS_COLUMNS}


def write(out_dir: Path, records: list[dict]) -> dict[str, int]:
    """Write all five files and return the row count of each."""
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, rows in tables(records).items():
        columns = COLUMNS[name]
        with open(out_dir / f"{name}.csv", "w", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(columns)
            writer.writerows([[cell(column, row.get(column)) for column in columns]
                              for row in rows])
        counts[name] = len(rows)
    return counts


def read_csv(path: Path) -> list[dict]:
    """One output file back as rows, with the numbers and flags typed. The page
    reads what was written rather than a second copy of it."""
    if not path.exists():
        return []
    with open(path, newline="") as handle:
        rows = list(csv.DictReader(handle))
    typed = []
    for row in rows:
        out = {}
        for key, value in row.items():
            if value == "":
                out[key] = None
            elif value in ("true", "false"):
                out[key] = value == "true"
            elif key in FLOAT_COLUMNS:
                out[key] = float(value)
            elif value.lstrip("-").isdigit():
                out[key] = int(value)
            else:
                out[key] = value
        typed.append(out)
    return typed
