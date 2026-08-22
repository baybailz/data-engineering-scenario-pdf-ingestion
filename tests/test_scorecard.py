"""The scorecard arithmetic. A citation is not a correctness proof, and the
numbers have to be able to say so."""

import json

from invoice_extract import scorecard

GOLDEN = [{
    "source_file": "inv_x", "invoice_number": "X-1", "vendor_name": "Vendor X",
    "invoice_date": "2026-07-05", "due_date": "2026-08-04", "currency": "GBP",
    "total": 161.0,
    "lines": [{"line_num": 1, "description": "Widget", "qty": 10,
               "unit_price": 12.5, "line_total": 125.0}],
    "expect_status": "landed",
}, {
    "source_file": "inv_y", "invoice_number": "Y-1", "vendor_name": "Vendor Y",
    "invoice_date": "2026-07-06", "due_date": None, "currency": "USD",
    "total": None, "lines": [], "expect_status": "quarantined",
}]


def golden_file(tmp_path):
    path = tmp_path / "invoices.json"
    path.write_text(json.dumps(GOLDEN))
    return path


def record(source_file, header, lines, citations, quarantine=None):
    return {"source_file": source_file, "model_name": "qwen2.5:3b", "page_count": 1,
            "extract_seconds": 1.0, "tokens_per_second": 100.0, "header": header,
            "lines": lines, "citations": citations, "quarantine": quarantine}


def test_a_perfect_read_scores_every_field(tmp_path):
    perfect = record("inv_x", dict(GOLDEN[0], **{}), GOLDEN[0]["lines"],
                     [{"field": "total", "verified": True}])
    card = scorecard.score([perfect], golden_file(tmp_path))
    assert card["fields_correct"] == card["fields_scored"] == 10
    assert card["field_accuracy"] == 1.0
    assert card["citation_verified_rate"] == 1.0


def test_a_fully_cited_read_can_still_be_wrong(tmp_path):
    # The whole argument for scoring against a golden set: every quote checked
    # out and a value beside one of them is still not the printed one.
    wrong = record("inv_x", dict(GOLDEN[0], total=99.0), GOLDEN[0]["lines"],
                   [{"field": "total", "verified": True}])
    card = scorecard.score([wrong], golden_file(tmp_path))
    assert card["citation_verified_rate"] == 1.0
    assert card["field_accuracy"] == 0.9
    assert next(f for f in card["fields"] if f["field"] == "total")["correct"] == 0


def test_money_is_compared_to_the_cent(tmp_path):
    near = record("inv_x", dict(GOLDEN[0], total=161.004), GOLDEN[0]["lines"],
                  [{"field": "total", "verified": True}])
    assert scorecard.score([near], golden_file(tmp_path))["field_accuracy"] == 1.0


def test_a_null_matches_only_a_null(tmp_path):
    blank = record("inv_x", dict(GOLDEN[0], due_date=None), GOLDEN[0]["lines"],
                   [{"field": "due_date", "verified": False}])
    card = scorecard.score([blank], golden_file(tmp_path))
    assert next(f for f in card["fields"] if f["field"] == "due_date")["correct"] == 0
    assert card["citation_verified_rate"] == 0.0


def test_quarantine_precision_and_recall(tmp_path):
    landed = record("inv_x", GOLDEN[0], GOLDEN[0]["lines"],
                    [{"field": "total", "verified": True}])
    held = record("inv_y", dict(GOLDEN[1]), [],
                  [{"field": "total", "verified": False}],
                  quarantine={"field": "total", "reason": "field_not_readable",
                              "detail": ""})
    card = scorecard.score([landed, held], golden_file(tmp_path))
    assert card["quarantined"] == 1
    assert card["quarantine_precision"] == 1.0
    assert card["quarantine_recall"] == 1.0
    assert card["invoices_scored"] == 2


def test_quarantining_the_wrong_invoice_costs_precision(tmp_path):
    held = record("inv_x", dict(GOLDEN[0], total=None), [],
                  [{"field": "total", "verified": False}],
                  quarantine={"field": "total", "reason": "field_not_cited",
                              "detail": ""})
    card = scorecard.score([held], golden_file(tmp_path))
    assert card["quarantine_precision"] == 0.0
    assert card["quarantine_recall"] is None


def test_an_unknown_file_is_not_scored(tmp_path):
    stray = record("inv_zzz", GOLDEN[0], [], [])
    assert scorecard.score([stray], golden_file(tmp_path))["invoices_scored"] == 0


def test_nothing_read_scores_zero_without_dividing_by_zero(tmp_path):
    card = scorecard.score([], golden_file(tmp_path))
    assert card["field_accuracy"] == 0.0
    assert card["citation_verified_rate"] == 0.0
    assert card["quarantine_precision"] is None
