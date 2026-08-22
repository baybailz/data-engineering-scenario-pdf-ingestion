"""The check, without a model. Every case here is one the eight invoices in
incoming/ actually produce."""

from invoice_extract import verify

PAGES = [
    "ACME LOGISTICS LTD\nInvoice AC-9930\nDate 05/07/2026\nDue 04/08/2026\n"
    "Currency GBP\nWidget crate, 40l 10 12.50 125.00\nTotal 125.00",
    "Continued\nBallast plate 5kg 4 9.00 36.00\nTotal 161.00",
]


def cite(page, quote):
    return verify.cited(PAGES, page, quote)


def test_quote_found_on_the_page_it_names():
    assert cite(1, "Date 05/07/2026")
    assert cite(2, "Ballast plate 5kg 4 9.00 36.00")


def test_quote_on_the_wrong_page_is_not_a_citation():
    # The line exists, but on page 2. Page attribution is where a 3B model
    # breaks first, so this is the case the check exists for.
    assert not cite(1, "Ballast plate 5kg 4 9.00 36.00")


def test_invented_quote_is_not_a_citation():
    assert not cite(1, "Date 2026-07-05")


def test_empty_or_out_of_range_page_is_not_a_citation():
    assert not cite(1, "")
    assert not cite(0, "Date 05/07/2026")
    assert not cite(3, "Date 05/07/2026")
    assert not cite(None, "Date 05/07/2026")


def test_quotation_marks_are_a_delimiter_not_content():
    assert cite(1, '"Date 05/07/2026"')


def test_whitespace_between_words_does_not_have_to_match():
    assert cite(1, "Date   05/07/2026")


def test_slashed_dates_are_day_first():
    assert verify.as_date("05/07/2026") == "2026-07-05"
    assert verify.as_date("2026-07-05") == "2026-07-05"
    assert verify.as_date("5 Jul 2026") == "2026-07-05"
    assert verify.as_date("Jul 5, 2026") == "2026-07-05"
    assert verify.as_date("not a date") is None


def test_a_reformatted_date_is_re_read_out_of_the_quote():
    # The model returns ISO for a slashed date it read. Its own value is not in
    # its own quote, so the printed one wins.
    assert verify.supported("invoice_date", "2026-05-07", "Date 05/07/2026") == "2026-07-05"


def test_a_date_that_is_not_in_the_quote_at_all_is_dropped():
    assert verify.supported("invoice_date", "2026-01-01", "Currency GBP") is None


def test_a_number_has_to_be_printed_in_its_own_quote():
    assert verify.supported("total", "125.00", "Total 125.00") == 125.0
    assert verify.supported("total", 125, "Total 125.00") == 125.0
    assert verify.supported("total", "126.00", "Total 125.00") is None


def test_a_decimal_point_is_not_dropped():
    assert verify.supported("unit_price", 42, "Hex bolt 200 0.42 84.00") is None
    assert verify.supported("unit_price", 0.42, "Hex bolt 200 0.42 84.00") == 0.42


def test_currency_has_to_be_a_known_code_and_be_in_the_quote():
    assert verify.supported("currency", "GBP", "Currency GBP") == "GBP"
    assert verify.supported("currency", "USD", "Currency GBP") is None
    assert verify.supported("currency", "XYZ", "Currency XYZ") is None


def test_the_row_census_counts_the_item_rows_the_document_has():
    assert verify.row_census(PAGES) == 2


def test_a_landed_invoice_is_clean():
    header = {"invoice_number": "AC-9930", "vendor_name": "ACME Logistics Ltd",
              "invoice_date": "2026-07-05", "due_date": "2026-08-04",
              "currency": "GBP", "total": 161.0}
    lines = [{"line_num": 1, "description": "Widget crate, 40l", "qty": 10,
              "unit_price": 12.5, "line_total": 125.0},
             {"line_num": 2, "description": "Ballast plate 5kg", "qty": 4,
              "unit_price": 9.0, "line_total": 36.0}]
    citations = [{"field": f"line.{n}.{c}", "verified": True, "quote": "x",
                  "quote_found": True, "value": None, "page": n}
                 for n in (1, 2) for c in verify.LINE_COLUMNS]
    verdict = verify.judge(PAGES, header, lines, citations)
    assert verdict["line_sum"] == 161.0
    assert verdict["flags"] == []
    assert verdict["quarantine"] is None


def test_a_printed_total_that_does_not_match_the_rows_is_flagged_not_rejected():
    header = {"invoice_number": "AC-9930", "vendor_name": "ACME Logistics Ltd",
              "invoice_date": "2026-07-05", "due_date": None,
              "currency": "GBP", "total": 200.0}
    lines = [{"line_num": 1, "line_total": 125.0}, {"line_num": 2, "line_total": 36.0}]
    citations = [{"field": f"line.{n}.{c}", "verified": True, "quote": "x",
                  "quote_found": True, "value": None, "page": n}
                 for n in (1, 2) for c in verify.LINE_COLUMNS]
    verdict = verify.judge(PAGES, header, lines, citations)
    assert verdict["flags"] == ["total_mismatch"]
    assert verdict["quarantine"] is None


def test_a_missing_item_row_is_reported_as_an_incomplete_read_not_a_mismatch():
    # A dropped row leaves a hole in the sum. Calling that a total mismatch
    # would blame the vendor for the model's mistake.
    header = {"invoice_number": "AC-9930", "vendor_name": "ACME Logistics Ltd",
              "invoice_date": "2026-07-05", "due_date": None,
              "currency": "GBP", "total": 161.0}
    lines = [{"line_num": 1, "line_total": 125.0}]
    citations = [{"field": f"line.1.{c}", "verified": True, "quote": "x",
                  "quote_found": True, "value": None, "page": 1}
                 for c in verify.LINE_COLUMNS]
    verdict = verify.judge(PAGES, header, lines, citations)
    assert verdict["flags"] == ["lines_incomplete"]


def test_an_unreadable_total_is_quarantined_with_the_quote_that_lost_it():
    # inv_007: the total cell reads TBD. Cited correctly, still unusable.
    header = {"invoice_number": "AC-9930", "vendor_name": "ACME Logistics Ltd",
              "invoice_date": "2026-07-05", "due_date": None,
              "currency": "GBP", "total": None}
    citations = [{"field": "total", "value": "TBD", "page": 1, "quote": "Total TBD",
                  "quote_found": True, "verified": False}]
    verdict = verify.judge(PAGES, header, [], citations)
    assert verdict["quarantine"] == {
        "field": "total", "reason": "field_not_readable",
        "detail": 'cited, but "TBD" is not a usable total'}


def test_a_field_quoted_off_the_wrong_page_quarantines_with_that_reason():
    header = {"invoice_number": None, "vendor_name": "ACME Logistics Ltd",
              "invoice_date": "2026-07-05", "due_date": None,
              "currency": "GBP", "total": 161.0}
    citations = [{"field": "invoice_number", "value": "AC-9930", "page": 2,
                  "quote": "Invoice AC-9930", "quote_found": False, "verified": False}]
    verdict = verify.judge(PAGES, header, [], citations)
    assert verdict["quarantine"]["reason"] == "field_not_cited"


def test_a_field_the_model_found_no_text_for_quarantines_as_not_found():
    header = {"invoice_number": "AC-9930", "vendor_name": None,
              "invoice_date": "2026-07-05", "due_date": None,
              "currency": "GBP", "total": 161.0}
    citations = [{"field": "vendor_name", "value": "", "page": 0, "quote": "",
                  "quote_found": False, "verified": False}]
    verdict = verify.judge(PAGES, header, [], citations)
    assert verdict["quarantine"]["reason"] == "field_not_found"


def test_a_missing_due_date_does_not_quarantine():
    # inv_006 prints no due date. That is a fact about the invoice, not a
    # failure to read it.
    header = {"invoice_number": "AC-9930", "vendor_name": "ACME Logistics Ltd",
              "invoice_date": "2026-07-05", "due_date": None,
              "currency": "GBP", "total": 161.0}
    assert verify.judge(PAGES, header, [], [])["quarantine"] is None


def test_check_header_drops_the_value_when_the_quote_is_not_on_the_page():
    answer = {field: {"value": "", "page": 1, "quote": ""}
              for field in verify.HEADER_FIELDS}
    answer["total"] = {"value": "161.00", "page": 1, "quote": "Total 161.00"}
    values, citations = verify.check_header(PAGES, answer)
    assert values["total"] is None
    assert next(c for c in citations if c["field"] == "total")["quote_found"] is False


def test_check_lines_keeps_a_row_only_when_all_four_columns_are_in_its_quote():
    answer = {"lines": [
        {"description": "Widget crate, 40l", "qty": 10, "unit_price": 12.5,
         "line_total": 125.0, "page": 1,
         "quote": "Widget crate, 40l 10 12.50 125.00"},
        {"description": "Ballast plate 5kg", "qty": 4, "unit_price": 9.0,
         "line_total": 99.0, "page": 2,
         "quote": "Ballast plate 5kg 4 9.00 36.00"},
    ]}
    rows, citations = verify.check_lines(PAGES, answer)
    assert rows[0]["line_total"] == 125.0
    assert rows[1]["line_total"] is None
    assert verify.verified_count(citations) == 4
