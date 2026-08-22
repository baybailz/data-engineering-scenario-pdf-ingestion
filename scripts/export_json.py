#!/usr/bin/env python3
"""Write docs/data/*.json for the page. Run after scripts/run.py.

    summary.json     queue state, row counts, headline numbers
    tables.json      the five output CSVs, read back as rows
    next_file.json   the PDF waiting in the queue, its text page by page
    logs.json        run history, one entry per run, plus the raw stdout
    models.json      the project source for the code browser
    model_data.json  the rows behind each output file, for the play button
    scorecard.json   extracted values against golden/invoices.json
    example.json     one extracted invoice in full, for the walkthrough slide
    prompts.json     the two prompts exactly as extract.py sends them

No database and no model: everything here is read off the CSVs in data/, the
extractions in state/ and the repo itself, so the page can never show a number
the outputs do not contain.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from invoice_extract import publish, scorecard  # noqa: E402

OUT = ROOT / "docs" / "data"
DATA = ROOT / "data"
CFG = json.loads((ROOT / "docs" / "scenario.json").read_text())
STATE_FILE = ROOT / "state" / "loaded_files.json"
EXTRACTED = ROOT / "state" / "extracted"
INCOMING = ROOT / "incoming"
GOLDEN = ROOT / "golden" / "invoices.json"
INCOMING_GLOB = CFG.get("incoming", {}).get("glob", "*.pdf")
HISTORY_LIMIT = 12
SOURCE_GLOBS = ["src/invoice_extract/*.py", "scripts/*.py", "tests/*.py",
                ".github/workflows/*.yml", ".github/actions/ollama/action.yml",
                "data/*.csv"]
TABLES = ["invoices", "invoice_lines", "citations", "quarantine", "status"]


def read_log(path: str | None) -> str:
    file = Path(path) if path else None
    return file.read_text(errors="replace").rstrip() if file and file.exists() else ""


def next_file_preview(name: str | None) -> dict:
    """The PDF at the head of the queue, as the text pdfplumber reads off it."""
    if not name:
        return {"name": None, "rows": [], "pages": []}
    with pdfplumber.open(INCOMING / f"{name}.pdf") as pdf:
        pages = [page.extract_text() or "" for page in pdf.pages]
    return {"name": f"{name}.pdf", "rows": [], "pages": pages}


def summary(tables: dict, card: dict, loaded: list[str], pending: list[str],
            now: str) -> dict:
    status = tables["status"]
    citations = tables["citations"]
    landed = [row for row in status if row["status"] == "landed"]
    flagged = [row for row in tables["invoices"] if not row["is_total_consistent"]]
    return {
        "generated_at": now,
        "files_loaded": loaded, "files_pending": pending,
        "next_file": pending[0] if pending else None,
        "row_counts": {name: len(rows) for name, rows in tables.items()},
        "invoices_read": len(status),
        "invoices_landed": len(landed),
        "invoices_quarantined": len(status) - len(landed),
        "fields_cited": sum(1 for c in citations if c["is_verified"]),
        "fields_extracted": len(citations),
        "totals_flagged": len(flagged),
        "field_accuracy": card["field_accuracy"],
        "citation_verified_rate": card["citation_verified_rate"],
        "model": card["model"],
    }


def history_entry(action: str, loaded: list[str], tables: dict, now: str) -> dict:
    """One row of the run log, one cell per pipeline step. It reads as a
    sentence because that is what a reviewer scans."""
    last = loaded[-1] if action != "reset" and loaded else None
    counts = (f'{len(tables["invoices"])} invoices · '
              f'{len(tables["invoice_lines"])} item rows · '
              f'{len(tables["quarantine"])} quarantined')
    if action == "reset":
        return {"extract": "reset · queue and extractions cleared",
                "verify": "nothing to check", "publish": "every output file empty",
                "loaded_file": None, "verified": 0, "unverified": 0}
    if last is None:
        return {"extract": "every invoice is already extracted", "verify": "—",
                "publish": counts, "loaded_file": None, "verified": 0, "unverified": 0}

    record = json.loads((EXTRACTED / f"{last}.json").read_text())
    cited = sum(1 for c in record["citations"] if c["verified"])
    extract = (f"{last}.pdf · {record['model_name']} · {record['extract_seconds']}s · "
               f"{record['tokens_per_second']} tok/s")
    notes = [f"{cited}/{len(record['citations'])} values verified"]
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
    return {"extract": extract, "verify": " · ".join(notes), "publish": counts,
            "loaded_file": last, "verified": cited,
            "unverified": len(record["citations"]) - cited}


def example(records: list[dict], loaded: list[str]) -> dict:
    """One extracted invoice in full, for the walkthrough slide: the page text
    pdfplumber produced and every field the model returned against it. Prefer an
    invoice that shows both outcomes, a verified quote and an unverified one."""
    candidates = [r for r in records if r["source_file"] in loaded]
    if not candidates:
        return {}
    mixed = [r for r in candidates
             if any(c["verified"] for c in r["citations"])
             and not all(c["verified"] for c in r["citations"])]
    multipage = [r for r in mixed if r["page_count"] > 1]
    record = (multipage or mixed or candidates)[0]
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


def prompts() -> dict:
    """The two prompts read out of the source at publish time, so the slide can
    never drift from the text that actually ran."""
    source = (ROOT / "src" / "invoice_extract" / "extract.py").read_text()
    out = {}
    for name in ("HEADER_PROMPT", "LINES_PROMPT"):
        body = source.split(f'{name} = """', 1)[1].split('"""', 1)[0]
        out[name.lower()] = body.replace("{{", "{").replace("}}", "}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-log")
    parser.add_argument("--action", default="load_next")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    loaded = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else []
    all_files = sorted(p.stem for p in INCOMING.glob(INCOMING_GLOB))
    pending = [name for name in all_files if name not in loaded]
    now = datetime.now(UTC).isoformat(timespec="seconds")

    tables = {name: publish.read_csv(DATA / f"{name}.csv") for name in TABLES}
    records = publish.read_records(EXTRACTED, loaded)
    card = scorecard.score(records, GOLDEN)

    entry = {"at": now, "action": args.action,
             **history_entry(args.action, loaded, tables, now)}
    entry["passed"] = entry.pop("verified")
    entry["failed"] = entry.pop("unverified")

    previous = []
    log_file = OUT / "logs.json"
    if args.action != "reset" and log_file.exists():
        try:
            previous = json.loads(log_file.read_text()).get("history", [])
        except (ValueError, OSError):
            previous = []
    logs = {"generated_at": now, "action": args.action, "passed": entry["passed"],
            "failed": entry["failed"], "history": (previous + [entry])[-HISTORY_LIMIT:],
            "python": read_log(args.python_log)}

    # The source, published from the repo itself so the deck can never drift
    # from the code. Nothing is generated here, so nothing is compiled.
    files, seen = [], set()
    for glob in SOURCE_GLOBS:
        for path in sorted(ROOT.glob(glob)):
            if path.is_file() and path not in seen:
                seen.add(path)
                files.append(path)
    models = {"files": [{"path": p.relative_to(ROOT).as_posix(), "sql": p.read_text()}
                        for p in files], "compiled": {}}

    for name, payload in [
        ("summary.json", summary(tables, card, loaded, pending, now)),
        ("tables.json", tables),
        ("next_file.json", next_file_preview(pending[0] if pending else None)),
        ("logs.json", logs), ("models.json", models),
        ("model_data.json", tables),
        ("scorecard.json", card), ("example.json", example(records, loaded)),
        ("prompts.json", prompts()),
    ]:
        (OUT / name).write_text(json.dumps(payload, indent=1, default=str) + "\n")
        print(f"wrote docs/data/{name}")


if __name__ == "__main__":
    main()
