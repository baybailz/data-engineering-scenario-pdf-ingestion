#!/usr/bin/env python3
"""One document, end to end.

    --action load_next   read the next PDF in the queue (default)
    --action reset       clear the queue, the extractions and the outputs

A run takes the next file out of incoming/, extracts it, checks every value
against the page it was quoted from, and rewrites data/*.csv from every
extraction so far. The extraction is written to state/extracted/<file>.json and
is never re-read from the model, which is what makes a re-run safe: the outputs
are a pure function of the state directory.

Env: OLLAMA_URL (default http://localhost:11434), OLLAMA_MODEL (qwen2.5:3b).
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from invoice_extract import publish  # noqa: E402
from invoice_extract.extract import extract  # noqa: E402

INCOMING = ROOT / "incoming"
DATA = ROOT / "data"
STATE = ROOT / "state"
EXTRACTED = STATE / "extracted"
STATE_FILE = STATE / "loaded_files.json"


def load_state() -> list[str]:
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else []


def save_state(loaded: list[str]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(loaded, indent=2) + "\n")


def queue(loaded: list[str]) -> list[str]:
    return [p.stem for p in sorted(INCOMING.glob("*.pdf")) if p.stem not in loaded]


def report(record: dict) -> None:
    verified = sum(1 for c in record["citations"] if c["verified"])
    print(f"[extract] {record['model_name']} · {record['extract_seconds']}s · "
          f"{record['tokens_per_second']} tok/s · {record['attempts']} call(s)")
    print(f"[verify] {verified}/{len(record['citations'])} fields verified against "
          f"{record['page_count']} page(s)")
    for flag in record["flags"]:
        print(f"[flag] {flag}")
    if record["quarantine"]:
        print(f"[quarantine] {record['quarantine']['field']} · "
              f"{record['quarantine']['reason']} · {record['quarantine']['detail']}")
    else:
        print(f"[landed] {record['header']['invoice_number']} · "
              f"{record['header']['currency']} {record['header']['total']:.2f}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", default="load_next", choices=["load_next", "reset"])
    args = parser.parse_args()

    loaded = load_state()
    EXTRACTED.mkdir(parents=True, exist_ok=True)

    if args.action == "reset":
        loaded = []
        shutil.rmtree(EXTRACTED)
        EXTRACTED.mkdir(parents=True)
        print("[reset] queue, extractions and outputs cleared")
    else:
        pending = queue(loaded)
        if not pending:
            print("[pickup] every invoice is already extracted")
        else:
            name = pending[0]
            print(f"[pickup] {name}.pdf")
            record = extract(INCOMING / f"{name}.pdf")
            (EXTRACTED / f"{name}.json").write_text(json.dumps(record, indent=1) + "\n")
            report(record)
            loaded.append(name)

    save_state(loaded)
    for name, count in publish.write(DATA, publish.read_records(EXTRACTED, loaded)).items():
        print(f"[publish] data/{name}.csv · {count} rows")


if __name__ == "__main__":
    main()
