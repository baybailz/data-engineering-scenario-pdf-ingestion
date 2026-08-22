# Invoices arrive as PDFs. They leave as rows with a page number on every field.

Accounts payable receives vendor invoices as PDFs in three different layouts, with
three different date formats, a total that does not add up, an item row split across
a page break, and one invoice whose total cell reads `TBD`. This is a standalone
service that reads each one with a local 3B model, checks every value against the
page it claims to have read it from, and writes plain CSV. No database, no
warehouse, no scheduler: a folder of PDFs in, five files out.

**[Live demo →](https://baybailz.github.io/data-engineering-scenario-pdf-ingestion/)** — a
presentation and a working console. The Run button dispatches a GitHub Actions workflow
that starts Ollama on the runner, extracts one invoice, verifies it, and commits the
outputs back to the page.

## The hard part

A language model will answer confidently about a document it half read. So it is not
allowed to just answer. For every field it must return the page number and the exact
line it took the value from:

```json
{"invoice_date": {"value":"05/07/2026","page":1,"quote":"Date 05/07/2026"}}
```

Python then checks that the quote occurs in that page's text, and that the value occurs
in its own quote. The eight invoices are built to make that check earn its keep:

| Invoice | The trap | What the check does with it |
|---|---|---|
| `inv_002` `inv_005` `inv_008` | every date is `DD/MM/YYYY` | the model likes to return `2026-05-07` for `05/07/2026`; that value is not in its own quote, so the date is re-read out of the quoted text |
| `inv_004` | printed total 641.45, item rows add to 596.45 | when its five rows all cite cleanly it lands with `is_total_consistent = false`, next to the money in `invoices.csv` |
| `inv_005` | an item row split across a page break, amounts on page 2 | page attribution is where a 3B model actually breaks: quotes taken off page 2 and labelled page 1 fail |
| `inv_006` | no due date printed at all | `has_due_date = false`, lands; a due date invented for it would fail its own quote |
| `inv_007` | the total cell reads `TBD` | cited correctly and still unusable → **quarantined**, `field_not_readable` |

A citation is not a correctness proof: the model can quote the right line and put the
wrong number beside it. `scorecard.py` measures both against `golden/invoices.json`, the
answer key written by the same script that drew the PDFs, and writes field accuracy,
citation rate, quarantine precision and quarantine recall. The console's scorecard tab
carries whatever the current numbers are; nothing on the page is typed by hand.

## How it works

1. **Generate** — `scripts/make_invoices.py` draws eight invoices in three layouts with
   reportlab and writes the golden answer key. Deterministic; run once, committed.
2. **Extract** — `extract.py` reads the text of each page with pdfplumber and sends it to
   Ollama twice: once for the six header fields, once for the item table. JSON schema on
   the response, temperature 0, a retry at a warmer temperature when the citation check
   comes back short, and a wall-clock budget on the retries.
3. **Verify** — `verify.py` requires every quote to occur on the page the model named,
   every value to occur in its own quote and parse to its type, and the number of item
   rows returned to match the number the page structurally has. A field that fails is
   nulled and flagged; an invoice missing one of the five required fields is quarantined
   with the field, the reason and the offending quote.
4. **Publish** — `publish.py` rewrites `data/*.csv` from `state/extracted/*.json`, so the
   outputs are a pure function of the state directory and a re-run costs nothing.
5. **Score** — `scorecard.py` compares what landed against the golden set: field accuracy,
   citation rate, and whether the right invoice was quarantined.

The tests never call a model. `verify.py` and `scorecard.py` are pure Python, and the
model call is stubbed with a fake Ollama, so CI runs `ruff` and 40 tests in about 15
seconds and never pulls 2 GB.

## What it costs

`qwen2.5:3b` on CPU, no GPU anywhere in this project.

| | This box (WSL2, Ryzen) | `ubuntu-latest` |
|---|---|---|
| generation | 110–115 tok/s | 13.7–14.1 tok/s |
| Ollama up with the model restored | already running | ~50 s |
| one invoice, extraction only | 4–14 s | 65–78 s |
| whole dispatch, checkout to commit | — | 2 min 20 s to 3 min |

The runner generates about eight times slower than this box, which is the whole tuning
problem. Retries are bounded by a wall clock, not a count (`EXTRACT_BUDGET_S`, 90 s), and
`num_predict` is capped at 500 tokens for the header and 1500 for the item table. Before
those caps the six-row two-page invoice spent 298 seconds on the runner, and timed out its
HTTP call on the try before that. The item-table cap is measured, not guessed: the longest
table in `incoming/` costs 1266 tokens, and a cap below that truncates the JSON mid-string,
which parses as nothing at all. With the caps the longest extraction is 78 seconds.

## Layout

```
incoming/            inv_001.pdf … inv_008.pdf, the raw data
golden/              invoices.json, the true value of every field
src/invoice_extract/ extract.py (pdfplumber + Ollama) · verify.py (the citation check)
                     publish.py (the CSVs) · scorecard.py (against the golden set)
scripts/             run.py — one document end to end · make_invoices.py · export_json.py
state/extracted/     one JSON record per document: pages, citations, values, flags
data/                invoices.csv · invoice_lines.csv · citations.csv
                     quarantine.csv · status.csv — the deliverable
tests/               the check, the scorecard math, extract.py against a fake Ollama
docs/                the presentation and console, published by Pages
```

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
curl localhost:11434/api/pull -d '{"name":"qwen2.5:3b"}'
.venv/bin/pytest -q
.venv/bin/python scripts/run.py --action reset
.venv/bin/python scripts/run.py --action load_next
.venv/bin/python scripts/export_json.py --action load_next
```

`OLLAMA_URL` and `OLLAMA_MODEL` override the endpoint and the model. Those are the same
commands the workflow runs.

## What I would add next

- A layout classifier, so a known vendor gets a prompt that names its own field labels.
- Word-level coordinates from pdfplumber, so a citation is a box on the page and not a line
  of text, which is what makes a reviewer's job fast.
- A second pass at higher precision only on the fields that failed, instead of re-reading
  the whole document.
