"""Score what was extracted against golden/invoices.json.

The honest part. The script that drew the PDFs also wrote the answer key, so
field accuracy, citation rate and quarantine precision are measured rather than
claimed.

A citation is not a correctness proof: the model can quote the right line and
put the wrong number beside it. That is exactly the gap this measures — the
citation rate says how much is traceable, the field accuracy says how much is
right, and the two are not the same number.
"""

import json
from pathlib import Path

HEADER_FIELDS = ["invoice_number", "vendor_name", "invoice_date", "due_date",
                 "currency", "total"]
LINE_COLUMNS = ["description", "qty", "unit_price", "line_total"]


def same(extracted, truth) -> bool:
    if extracted is None or truth is None:
        return extracted is None and truth is None
    if isinstance(truth, int | float):
        try:
            return abs(float(extracted) - float(truth)) <= 0.01
        except (TypeError, ValueError):
            return False
    return str(extracted).strip().lower() == str(truth).strip().lower()


def score(records: list[dict], golden_path: Path) -> dict:
    """Every processed invoice, scored against the golden set."""
    truth = {row["source_file"]: row for row in json.loads(golden_path.read_text())}
    tally = {field: [0, 0] for field in HEADER_FIELDS + LINE_COLUMNS}
    rows, cited, citations = [], 0, 0
    quarantined = correct_quarantine = expected_quarantine = 0

    for record in records:
        gold = truth.get(record["source_file"])
        if gold is None:
            continue
        right = total = 0
        for field in HEADER_FIELDS:
            hit = same(record["header"].get(field), gold[field])
            tally[field][0] += int(hit)
            tally[field][1] += 1
            right += int(hit)
            total += 1
        golden_lines = {line["line_num"]: line for line in gold["lines"]}
        for line in record["lines"]:
            golden_line = golden_lines.get(line["line_num"])
            for column in LINE_COLUMNS:
                hit = golden_line is not None and same(line[column], golden_line[column])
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
        "model": next((r["model_name"] for r in records), None),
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
