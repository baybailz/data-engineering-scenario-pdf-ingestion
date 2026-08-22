"""extract.py against a fake Ollama.

CI never needs a model. Every model call in these tests is answered by a stub
that reads the prompt and hands back a canned JSON body in Ollama's own
response shape, which is enough to exercise the retry loop, the ranking, the
timeout handling and one whole document end to end.
"""

import io
import json
import urllib.error

import pytest

from invoice_extract import extract as ex
from invoice_extract import publish, verify

PAGES = [
    "ACME LOGISTICS LTD\nInvoice AC-9930\nDate 05/07/2026\nDue 04/08/2026\n"
    "Currency GBP\nDescription Qty Unit Price Amount\n"
    "Widget crate, 40l 10 12.50 125.00\nTotal GBP 125.00",
]

GOOD_HEADER = {
    "invoice_number": {"value": "AC-9930", "page": 1, "quote": "Invoice AC-9930"},
    "vendor_name": {"value": "ACME LOGISTICS LTD", "page": 1,
                    "quote": "ACME LOGISTICS LTD"},
    "invoice_date": {"value": "05/07/2026", "page": 1, "quote": "Date 05/07/2026"},
    "due_date": {"value": "04/08/2026", "page": 1, "quote": "Due 04/08/2026"},
    "currency": {"value": "GBP", "page": 1, "quote": "Currency GBP"},
    "total": {"value": "125.00", "page": 1, "quote": "Total GBP 125.00"},
}
GOOD_LINES = {"lines": [{"description": "Widget crate, 40l", "qty": 10,
                         "unit_price": 12.5, "line_total": 125.0, "page": 1,
                         "quote": "Widget crate, 40l 10 12.50 125.00"}]}


class FakeOllama:
    """Answers /api/generate. `header` and `lines` are lists: one entry per
    call, so a test can make the first attempt bad and the second one good."""

    def __init__(self, header, lines, tokens=120, seconds=1.2):
        self.header, self.lines = list(header), list(lines)
        self.tokens, self.seconds = tokens, seconds
        self.prompts = []

    def __call__(self, request, timeout=None):
        body = json.loads(request.data)
        self.prompts.append(body["prompt"])
        queue = self.lines if "item table" in body["prompt"] else self.header
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        payload = {"response": json.dumps(answer), "eval_count": self.tokens,
                   "eval_duration": int(self.seconds * 1e9)}
        return io.BytesIO(json.dumps(payload).encode())


@pytest.fixture(autouse=True)
def local_model(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "test-model")
    monkeypatch.setenv("EXTRACT_BUDGET_S", "30")
    monkeypatch.setattr("time.sleep", lambda _s: None)


def serve(monkeypatch, fake):
    monkeypatch.setattr("urllib.request.urlopen", fake)
    return fake


def test_a_clean_answer_is_read_in_one_call_each(monkeypatch):
    fake = serve(monkeypatch, FakeOllama([GOOD_HEADER], [GOOD_LINES]))
    header, citations, stats = ex.read_header(PAGES, ex.as_document(PAGES), 1e18)
    assert header["total"] == 125.0
    assert header["invoice_date"] == "2026-07-05"
    assert stats["attempts"] == 1
    assert verify.verified_count(citations) == 6
    assert len(fake.prompts) == 1


def test_a_short_answer_is_retried_and_the_better_attempt_wins(monkeypatch):
    bad = dict(GOOD_HEADER, total={"value": "999.00", "page": 1,
                                   "quote": "Total GBP 999.00"})
    serve(monkeypatch, FakeOllama([bad, GOOD_HEADER], [GOOD_LINES]))
    header, citations, stats = ex.read_header(PAGES, ex.as_document(PAGES), 1e18)
    assert stats["attempts"] == 2
    assert header["total"] == 125.0
    assert verify.verified_count(citations) == 6


def test_a_spent_budget_stops_the_retries_and_keeps_the_best_so_far(monkeypatch):
    bad = dict(GOOD_HEADER, total={"value": "999.00", "page": 1,
                                   "quote": "Total GBP 999.00"})
    serve(monkeypatch, FakeOllama([bad], [GOOD_LINES]))
    header, _citations, stats = ex.read_header(PAGES, ex.as_document(PAGES), 0)
    assert stats["attempts"] == 1
    assert header["total"] is None
    assert header["invoice_number"] == "AC-9930"


def test_the_item_table_stops_when_it_matches_the_row_census(monkeypatch):
    serve(monkeypatch, FakeOllama([GOOD_HEADER], [GOOD_LINES]))
    rows, citations, stats = ex.read_lines(PAGES, ex.as_document(PAGES), 1e18)
    assert [row["line_total"] for row in rows] == [125.0]
    assert stats["attempts"] == 1
    assert verify.verified_count(citations) == 4


def test_a_truncated_item_table_is_retried_against_the_row_census(monkeypatch):
    serve(monkeypatch, FakeOllama([GOOD_HEADER], [{"lines": []}, GOOD_LINES]))
    rows, _citations, stats = ex.read_lines(PAGES, ex.as_document(PAGES), 1e18)
    assert stats["attempts"] == 2
    assert len(rows) == 1


def test_unparseable_output_is_an_empty_answer_not_an_exception(monkeypatch):
    def broken(_request, timeout=None):
        return io.BytesIO(json.dumps({"response": "sorry, I cannot do that",
                                      "eval_count": 5, "eval_duration": 1}).encode())

    monkeypatch.setattr("urllib.request.urlopen", broken)
    answer = ex.ollama_json("hi", ex.HEADER_SCHEMA, 10, 0.0)
    assert answer["data"] == {}


def test_a_dead_endpoint_raises_after_three_tries(monkeypatch):
    calls = []

    def refused(request, timeout=None):
        calls.append(1)
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", refused)
    with pytest.raises(RuntimeError, match="did not answer"):
        ex.ollama_json("hi", ex.HEADER_SCHEMA, 10, 0.0)
    assert len(calls) == 3


def test_the_endpoint_and_model_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://elsewhere:9999/")
    seen = {}

    def capture(request, timeout=None):
        seen["url"] = request.full_url
        seen["model"] = json.loads(request.data)["model"]
        seen["timeout"] = timeout
        return io.BytesIO(json.dumps({"response": "{}", "eval_count": 0,
                                      "eval_duration": 0}).encode())

    monkeypatch.setenv("OLLAMA_TIMEOUT", "7")
    monkeypatch.setattr("urllib.request.urlopen", capture)
    ex.ollama_json("hi", ex.HEADER_SCHEMA, 10, 0.0)
    assert seen == {"url": "http://elsewhere:9999/api/generate",
                    "model": "test-model", "timeout": 7}


# ---------- one real PDF, one canned answer ----------
def canned(pages: list[str]) -> tuple[dict, dict]:
    """Answers for incoming/inv_001.pdf, built out of the page text itself so
    the quotes are the printed lines and the citation check has real work."""
    def line_with(token: str) -> str:
        return next(line for line in pages[0].split("\n") if token in line)

    header = {
        "invoice_number": {"value": "NT-4471", "page": 1,
                           "quote": line_with("NT-4471")},
        "vendor_name": {"value": "Northwind Traders", "page": 1,
                        "quote": "Northwind Traders"},
        "invoice_date": {"value": "2026-07-02", "page": 1,
                         "quote": line_with("Invoice Date")},
        "due_date": {"value": "2026-08-01", "page": 1,
                     "quote": line_with("Payment Due")},
        "currency": {"value": "USD", "page": 1, "quote": line_with("Currency:")},
        "total": {"value": "241.00", "page": 1, "quote": line_with("Invoice Total")},
    }
    lines = {"lines": [
        {"description": "Hex bolt M10x50, zinc", "qty": 200, "unit_price": 0.42,
         "line_total": 84.0, "page": 1, "quote": line_with("Hex bolt")},
        {"description": "Steel washer M10", "qty": 500, "unit_price": 0.08,
         "line_total": 40.0, "page": 1, "quote": line_with("Steel washer")},
        {"description": "Threadlocker 243, 50ml", "qty": 12, "unit_price": 9.75,
         "line_total": 117.0, "page": 1, "quote": line_with("Threadlocker")},
    ]}
    return header, lines


def test_one_pdf_end_to_end_produces_the_five_output_files(monkeypatch, tmp_path):
    root = ex.Path(__file__).resolve().parents[1]
    pdf = root / "incoming" / "inv_001.pdf"
    header, lines = canned(ex.page_text(pdf))
    serve(monkeypatch, FakeOllama([header], [lines]))

    record = ex.extract(pdf)
    assert record["source_file"] == "inv_001"
    assert record["header"]["invoice_number"] == "NT-4471"
    assert record["header"]["total"] == 241.0
    assert record["line_sum"] == 241.0
    assert record["expected_lines"] == 3
    assert record["flags"] == []
    assert record["quarantine"] is None
    assert all(citation["verified"] for citation in record["citations"])

    counts = publish.write(tmp_path, [record])
    assert counts == {"invoices": 1, "invoice_lines": 3, "citations": 18,
                      "quarantine": 0, "status": 1}
    invoices = publish.read_csv(tmp_path / "invoices.csv")
    assert invoices[0]["total_amount"] == 241.0
    assert invoices[0]["is_total_consistent"] is True
    assert invoices[0]["are_lines_complete"] is True
    assert publish.read_csv(tmp_path / "status.csv")[0]["status"] == "landed"


def test_a_quarantined_document_lands_in_quarantine_and_not_in_invoices(monkeypatch,
                                                                        tmp_path):
    root = ex.Path(__file__).resolve().parents[1]
    pdf = root / "incoming" / "inv_001.pdf"
    header, lines = canned(ex.page_text(pdf))
    header["total"] = {"value": "TBD", "page": 1, "quote": "Invoice Total USD 241.00"}
    serve(monkeypatch, FakeOllama([header], [lines]))

    record = ex.extract(pdf)
    assert record["quarantine"]["field"] == "total"
    assert record["quarantine"]["reason"] == "field_not_readable"

    counts = publish.write(tmp_path, [record])
    assert counts["invoices"] == 0
    assert counts["invoice_lines"] == 0
    assert counts["quarantine"] == 1
    assert publish.read_csv(tmp_path / "status.csv")[0]["status"] == "quarantined"
