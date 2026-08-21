# Invoices arrive as PDFs. They leave as rows with a page number on every field.

Accounts payable receives vendor invoices as PDFs in three different layouts, with
three different date formats, a total that does not add up, an item row split across
a page break, and one invoice whose total cell reads `TBD`. This pipeline reads each
one with a local 3B model, checks every value it returns against the page it claims
to have read it from, and lands only what it can trace.

**[Live demo →](https://baybailz.github.io/data-engineering-scenario-pdf-ingestion/)** — a
presentation and a working console. The Run button dispatches a GitHub Actions workflow
that starts Ollama on the runner, extracts one invoice, runs `dbt build`, and publishes
the result back to the page.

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
| `inv_004` | printed total 641.45, item rows add to 596.45 | when its five rows all cite cleanly it lands with `is_total_consistent = false`, and `dm_payables` counts it next to the money |
| `inv_005` | an item row split across a page break, amounts on page 2 | page attribution is where a 3B model actually breaks: quotes taken off page 2 and labelled page 1 fail |
| `inv_006` | no due date printed at all | `has_due_date = false`, lands; a due date invented for it would fail its own quote |
| `inv_007` | the total cell reads `TBD` | cited correctly and still unusable → **quarantined**, `field_not_readable` |

A citation is not a correctness proof: the model can quote the right line and put the
wrong number beside it. `scorecard.json` measures both, against `golden/invoices.json` —
the answer key written by the same script that drew the PDFs. The console's scorecard tab
carries the current numbers; a full eight-invoice pass on this box scores 93–95% of fields
correct, with the same share of them traceable to the page they were quoted from.

## How it works

1. **Generate** — `scripts/make_invoices.py` draws eight invoices in three layouts with
   reportlab and writes the golden answer key. Deterministic; run once, committed.
2. **Extract** — `scripts/run.py` pulls the next PDF, reads the text of each page with
   pdfplumber, and sends it to Ollama twice: once for the six header fields, once for the
   item table. JSON schema on the response, temperature 0, a retry at a warmer temperature
   when the citation check comes back short, and a wall-clock budget on the retries.
3. **Check** — every quote must occur on the page the model named, every value must occur
   in its own quote and parse to its type, and the number of item rows returned must match
   the number of rows the page structurally has. A field that fails is nulled and flagged;
   an invoice missing one of the five required fields goes to `invoice_quarantine` with the
   field, the reason and the offending quote.
4. **Land** — the results become four seeds (`invoice_landing`, `invoice_line_landing`,
   `invoice_field_citation`, `invoice_quarantine`), rebuilt from `state/extracted/*.json`
   so the seeds are a pure function of state and a re-run costs nothing.
5. **Build** — dbt: stage → transform (validations as columns) → conformed (`fact_invoice`
   incremental on `invoice_key`, `dim_field_citation` as the audit trail) → `dm_payables`.
   68 tests, including one that fails the build if a landed invoice is missing a verified
   citation, and one that fails it if the consistency flag disagrees with the arithmetic.

## What it costs

`qwen2.5:3b` on CPU, no GPU anywhere in this project.

| | This box (WSL2, Ryzen) | `ubuntu-latest` |
|---|---|---|
| generation | 108–112 tok/s | 13.6–15.7 tok/s |
| Ollama up with the model restored | already running | ~50 s |
| one invoice, extraction only | 5–14 s typical, 67 s worst case | 48–70 s |
| whole dispatch, checkout to commit | — | 2 min 40 s to 3 min 30 s |

The runner generates about seven times slower than this box, which is the whole tuning
problem. Retries are bounded by a wall clock rather than a count (`EXTRACT_BUDGET_S`, 90 s),
and `num_predict` is capped at 500 tokens for the header and 1100 for the item table, which
bounds the time as much as the length. Before those caps the six-row two-page invoice spent
298 seconds on the runner and timed out its HTTP call on the try before that; with them the
longest extraction is 70 seconds and the rest of a dispatch is restoring the model cache,
which is the part that varies. CI does not run the model at all: it builds and tests against
the committed extractions in about 40 seconds.

## Layout

```
incoming/          inv_001.pdf … inv_008.pdf, the raw data
golden/            invoices.json, the true value of every field
scripts/           make_invoices.py · run.py (extract + check) · scenario.py (scorecard)
state/extracted/   one JSON record per document: pages, citations, values, flags
seeds/             the landing tables run.py rebuilds
models/stage/      rename and type: invoice, line, citation, quarantine
models/transform/  trn_tbl_invoice — is_total_consistent · has_due_date · all_fields_cited
models/conformed/  dim_vendor · fact_invoice · fact_invoice_line
                   dim_invoice_status · dim_field_citation
models/datamart/   dm_payables — open totals by vendor and due bucket
tests/             landed invoices are fully cited · the total flag matches the arithmetic
docs/              the presentation and console, published by Pages
```

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
curl localhost:11434/api/pull -d '{"name":"qwen2.5:3b"}'
export DBT_PROFILES_DIR=.
.venv/bin/python scripts/run.py --action reset && .venv/bin/dbt build --select tag:scenario --full-refresh
.venv/bin/python scripts/run.py --action load_next && .venv/bin/dbt build --select tag:scenario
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
