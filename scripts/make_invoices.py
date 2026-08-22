#!/usr/bin/env python3
"""Generate the eight vendor invoices in incoming/ and the golden answer key.

The PDFs are the raw data for this scenario, so they are generated rather than
scraped: the true value of every field is known, which is what makes the
scorecard in scripts/scenario.py possible. Three vendors, three visibly
different layouts, three date formats, and five deliberate traps:

  inv_004  printed total does not equal the sum of its lines
  inv_005  a line item split across a page break (description page 1, amounts page 2)
  inv_006  no due date printed at all
  inv_007  the total cell reads "TBD"
  baltic   every date is DD/MM/YYYY

Run it once; the output is committed. Deterministic (rl_config.invariant),
so re-running produces byte-identical files.

    python scripts/make_invoices.py
"""

import json
from datetime import date
from pathlib import Path

from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

rl_config.invariant = 1

ROOT = Path(__file__).resolve().parents[1]
INCOMING = ROOT / "incoming"
GOLDEN = ROOT / "golden" / "invoices.json"
W, H = LETTER

# Every value below is the truth. The layout functions decide how it is
# printed; scripts/run.py has to get back to exactly this.
INVOICES = [
    {
        "source_file": "inv_001", "layout": "northwind",
        "invoice_number": "NT-4471", "vendor_name": "Northwind Traders",
        "invoice_date": "2026-07-02", "due_date": "2026-08-01",
        "currency": "USD", "total": 241.00,
        "lines": [
            ["Hex bolt M10x50, zinc", 200, 0.42, 84.00],
            ["Steel washer M10", 500, 0.08, 40.00],
            ["Threadlocker 243, 50ml", 12, 9.75, 117.00],
        ],
    },
    {
        "source_file": "inv_002", "layout": "baltic",
        "invoice_number": "BAL-2026-0188", "vendor_name": "Baltic Supply GmbH",
        "invoice_date": "2026-07-05", "due_date": "2026-08-04",
        "currency": "EUR", "total": 760.80,
        "lines": [
            ["Aluminium profile 40x40, 2m", 24, 18.60, 446.40],
            ["Corner bracket 40 series", 96, 2.15, 206.40],
            ["T-slot nut M8", 240, 0.34, 81.60],
            ["End cap 40x40 black", 48, 0.55, 26.40],
        ],
    },
    {
        "source_file": "inv_003", "layout": "cascade",
        "invoice_number": "CIS-90114", "vendor_name": "Cascade Industrial Supply",
        "invoice_date": "2026-07-09", "due_date": "2026-08-08",
        "currency": "USD", "total": 738.00,
        "lines": [
            ["Nitrile gloves, size large", 40, 11.25, 450.00],
            ["Safety glasses, clear AF", 60, 4.80, 288.00],
        ],
    },
    {
        "source_file": "inv_004", "layout": "northwind",
        "invoice_number": "NT-4488", "vendor_name": "Northwind Traders",
        "invoice_date": "2026-07-14", "due_date": "2026-08-13",
        "currency": "USD", "total": 641.45,          # the lines add to 596.45
        "lines": [
            ["Ball bearing 6204-2RS", 30, 5.90, 177.00],
            ["Shaft collar 20mm", 45, 3.25, 146.25],
            ["Retaining ring 20mm", 100, 0.62, 62.00],
            ["Grease cartridge EP2", 18, 6.40, 115.20],
            ["Bearing puller, 3-jaw", 2, 48.00, 96.00],
        ],
    },
    {
        "source_file": "inv_005", "layout": "baltic",
        "invoice_number": "BAL-2026-0203", "vendor_name": "Baltic Supply GmbH",
        "invoice_date": "2026-07-17", "due_date": "2026-08-16",
        "currency": "EUR", "total": 2652.30,
        "split_after": 4,                            # page break inside line 5
        "lines": [
            ["Aluminium profile 45x45, 3m", 18, 31.40, 565.20],
            ["Corner bracket 45 series", 72, 3.05, 219.60],
            ["T-slot nut M10", 180, 0.48, 86.40],
            ["Hinge 45 series, zinc", 24, 7.90, 189.60],
            ["Precision bearing assembly, 40 mm bore", 12, 84.50, 1014.00],
            ["Linear rail 20mm, 1.5m", 6, 96.25, 577.50],
        ],
    },
    {
        "source_file": "inv_006", "layout": "cascade",
        "invoice_number": "CIS-90137", "vendor_name": "Cascade Industrial Supply",
        "invoice_date": "2026-07-21", "due_date": None,
        "currency": "USD", "total": 335.70,
        "lines": [
            ["Shop towel roll, blue", 24, 5.15, 123.60],
            ["Degreaser concentrate, drum", 9, 17.40, 156.60],
            ["Spray bottle, 750ml", 30, 1.85, 55.50],
        ],
    },
    {
        "source_file": "inv_007", "layout": "northwind",
        "invoice_number": "NT-4502", "vendor_name": "Northwind Traders",
        "invoice_date": "2026-07-25", "due_date": "2026-08-24",
        "currency": "USD", "total": None,            # printed as TBD
        "lines": [
            ["Roller chain #50, 10ft", 8, 34.20, 273.60],
            ["Connecting link #50", 24, 2.10, 50.40],
            ["Sprocket 50B15", 6, 21.75, 130.50],
            ["Chain breaker tool", 1, 57.00, 57.00],
        ],
    },
    {
        "source_file": "inv_008", "layout": "baltic",
        "invoice_number": "BAL-2026-0219", "vendor_name": "Baltic Supply GmbH",
        "invoice_date": "2026-07-29", "due_date": "2026-08-28",
        "currency": "EUR", "total": 307.00,
        "lines": [
            ["Cable drag chain 15x30, 1m", 20, 12.80, 256.00],
            ["Cable tie 200mm, pack 100", 15, 3.40, 51.00],
        ],
    },
]

VENDOR_ADDRESS = {
    "Northwind Traders": ["1420 Kirkland Ave, Suite 300", "Seattle, WA 98109"],
    "Baltic Supply GmbH": ["Hafenstrasse 44", "20457 Hamburg, Germany"],
    "Cascade Industrial Supply": ["8801 SE Foster Road", "Portland, OR 97266"],
}
BILL_TO = ["Meridian Manufacturing Co.", "600 Congress Ave, Floor 12", "Austin, TX 78701"]


def money(v: float) -> str:
    return f"{v:,.2f}"


# --- date formats: one per vendor layout, which is the whole point ---
def iso(d: str) -> str:
    return d


def slashed(d: str) -> str:
    y, m, dd = d.split("-")
    return f"{dd}/{m}/{y}"


def spelled(d: str) -> str:
    return date.fromisoformat(d).strftime("%d %b %Y")


DATE_FMT = {"northwind": iso, "baltic": slashed, "cascade": spelled}


RULE_COLOR = colors.HexColor("#99a3ad")


def rule(c, y, x0=54, x1=W - 54, width=0.6, color=None):
    c.setStrokeColor(color or RULE_COLOR)
    c.setLineWidth(width)
    c.line(x0, y, x1, y)


def line_row(c, y, cells, bold=False):
    c.setFont("Helvetica-Bold" if bold else "Helvetica", 9.5)
    c.drawString(54, y, cells[0])
    for x, txt in zip((362, 432, 522), cells[1:], strict=False):
        c.drawRightString(x, y, txt)


# --- layout A: Northwind, plain left block, ISO dates ---
def draw_northwind(c, inv, page_lines, first, last):
    fmt = DATE_FMT["northwind"]
    y = H - 62
    if first:
        c.setFont("Helvetica-Bold", 17)
        c.drawString(54, y, inv["vendor_name"])
        c.setFont("Helvetica", 9)
        for addr in VENDOR_ADDRESS[inv["vendor_name"]]:
            y -= 12
            c.drawString(54, y, addr)
        y -= 30
        c.setFont("Helvetica-Bold", 13)
        c.drawString(54, y, "INVOICE")
        y -= 20
        c.setFont("Helvetica", 9.5)
        for label, val in [
            ("Invoice No.", inv["invoice_number"]),
            ("Invoice Date", fmt(inv["invoice_date"])),
            ("Payment Due", fmt(inv["due_date"]) if inv["due_date"] else None),
            ("Currency", inv["currency"]),
        ]:
            if val is None:
                continue
            c.drawString(54, y, f"{label}: {val}")
            y -= 14
        y -= 8
        c.setFont("Helvetica", 9)
        c.drawString(54, y, "Bill To: " + BILL_TO[0])
        y -= 12
        c.drawString(54, y, BILL_TO[1] + ", " + BILL_TO[2])
        y -= 26
    else:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(54, y, f"{inv['vendor_name']} — invoice {inv['invoice_number']} (continued)")
        y -= 26
    rule(c, y + 12)
    line_row(c, y, ["Description", "Qty", "Unit Price", "Amount"], bold=True)
    y -= 6
    rule(c, y)
    y -= 16
    for desc, qty, unit, amt in page_lines:
        line_row(c, y, [desc, str(qty), money(unit), money(amt)])
        y -= 16
    if last:
        rule(c, y + 5)
        y -= 12
        c.setFont("Helvetica-Bold", 10.5)
        c.drawRightString(432, y, "Invoice Total")
        total = "TBD" if inv["total"] is None else f"{inv['currency']} {money(inv['total'])}"
        c.drawRightString(522, y, total)
        y -= 30
        c.setFont("Helvetica", 8.5)
        c.setFillColor(colors.HexColor("#5b6570"))
        c.drawString(54, y, "Net 30. Remit to Northwind Traders, account 8841-22190.")
        c.setFillColor(colors.black)


# --- layout B: Baltic, boxed right-hand header, DD/MM/YYYY dates ---
def draw_baltic(c, inv, page_lines, first, last):
    fmt = DATE_FMT["baltic"]
    y = H - 62
    if first:
        c.setFont("Helvetica-Bold", 15)
        c.drawString(54, y, inv["vendor_name"])
        c.setFont("Helvetica", 8.5)
        c.setFillColor(colors.HexColor("#5b6570"))
        c.drawString(54, y - 13, ", ".join(VENDOR_ADDRESS[inv["vendor_name"]]))
        c.setFillColor(colors.black)
        c.setStrokeColor(colors.HexColor("#c3cbd3"))
        c.setLineWidth(0.8)
        c.rect(330, y - 84, 228, 92)
        by = y - 4
        c.setFont("Helvetica-Bold", 10)
        c.drawString(340, by, "Rechnung")
        by -= 18
        c.setFont("Helvetica", 9)
        for label, val in [
            ("Invoice #", inv["invoice_number"]),
            ("Date", fmt(inv["invoice_date"])),
            ("Payment due", fmt(inv["due_date"]) if inv["due_date"] else None),
            ("Currency", inv["currency"]),
        ]:
            if val is None:
                continue
            c.drawString(340, by, label)
            c.drawRightString(548, by, val)
            by -= 16
        y -= 110
        c.setFont("Helvetica", 9)
        c.drawString(54, y, "Billed to " + BILL_TO[0] + ", " + BILL_TO[1])
        y -= 26
    else:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(54, y, f"Invoice {inv['invoice_number']} — page 2 of 2 (continued)")
        y -= 26
    rule(c, y + 12)
    line_row(c, y, ["Position", "Menge / Qty", "Unit Price", "Line Total"], bold=True)
    y -= 6
    rule(c, y)
    y -= 16
    for row in page_lines:
        if row[1] is None:                      # description-only half of a split row
            c.setFont("Helvetica", 9.5)
            c.drawString(54, y, row[0])
        elif row[0] is None:                    # amounts-only half, on the next page
            line_row(c, y, ["(continued from page 1)", str(row[1]), money(row[2]), money(row[3])])
        else:
            line_row(c, y, [row[0], str(row[1]), money(row[2]), money(row[3])])
        y -= 16
    if last:
        rule(c, y + 5)
        y -= 12
        c.setFont("Helvetica-Bold", 10.5)
        c.drawRightString(432, y, "Gesamt / Total")
        total = "TBD" if inv["total"] is None else f"{inv['currency']} {money(inv['total'])}"
        c.drawRightString(522, y, total)
        y -= 30
        c.setFont("Helvetica", 8.5)
        c.setFillColor(colors.HexColor("#5b6570"))
        c.drawString(54, y, "Zahlbar innerhalb 30 Tagen. IBAN DE44 2005 0550 1234 5678 90.")
        c.setFillColor(colors.black)


# --- layout C: Cascade, centred title, spelled-out dates ---
def draw_cascade(c, inv, page_lines, first, last):
    fmt = DATE_FMT["cascade"]
    y = H - 70
    if first:
        c.setFont("Helvetica-Bold", 19)
        c.drawCentredString(W / 2, y, inv["vendor_name"].upper())
        c.setFont("Helvetica", 8.5)
        c.drawCentredString(W / 2, y - 14, ", ".join(VENDOR_ADDRESS[inv["vendor_name"]]))
        y -= 40
        rule(c, y, width=1.2, color=colors.HexColor("#14171d"))
        y -= 20
        c.setFont("Helvetica-Bold", 9)
        labels = [("INVOICE NUMBER", inv["invoice_number"]), ("ISSUED", fmt(inv["invoice_date"]))]
        if inv["due_date"]:
            labels.append(("DUE", fmt(inv["due_date"])))
        labels.append(("CURRENCY", inv["currency"]))
        step = (W - 108) / len(labels)
        for i, (label, _) in enumerate(labels):
            c.setFillColor(colors.HexColor("#5b6570"))
            c.drawString(54 + i * step, y, label)
        c.setFillColor(colors.black)
        y -= 15
        c.setFont("Helvetica", 10.5)
        for i, (_, val) in enumerate(labels):
            c.drawString(54 + i * step, y, val)
        y -= 22
        rule(c, y)
        y -= 22
        c.setFont("Helvetica", 9)
        c.drawString(54, y, "Sold to " + BILL_TO[0] + ", " + BILL_TO[1] + ", " + BILL_TO[2])
        y -= 28
    else:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(54, y, f"{inv['invoice_number']} (continued)")
        y -= 26
    line_row(c, y, ["ITEM", "QTY", "RATE", "EXTENDED"], bold=True)
    y -= 6
    rule(c, y)
    y -= 16
    for desc, qty, unit, amt in page_lines:
        line_row(c, y, [desc, str(qty), money(unit), money(amt)])
        y -= 16
    if last:
        rule(c, y + 5)
        y -= 14
        c.setFont("Helvetica-Bold", 11)
        c.drawRightString(432, y, "TOTAL DUE")
        total = "TBD" if inv["total"] is None else f"{inv['currency']} {money(inv['total'])}"
        c.drawRightString(522, y, total)
        y -= 30
        c.setFont("Helvetica", 8.5)
        c.setFillColor(colors.HexColor("#5b6570"))
        c.drawString(54, y, "Questions: ap@cascadeindustrial.example, terms net 30")
        c.setFillColor(colors.black)


DRAW = {"northwind": draw_northwind, "baltic": draw_baltic, "cascade": draw_cascade}


def pages_for(inv) -> list[list]:
    """Split the line items into pages. A split_after invoice breaks a row in two."""
    lines = [list(row) for row in inv["lines"]]
    cut = inv.get("split_after")
    if cut is None:
        return [lines]
    head = lines[:cut] + [[lines[cut][0], None, None, None]]
    tail = [[None, lines[cut][1], lines[cut][2], lines[cut][3]]] + lines[cut + 1:]
    return [head, tail]


def build(inv) -> None:
    path = INCOMING / f"{inv['source_file']}.pdf"
    c = canvas.Canvas(str(path), pagesize=LETTER, invariant=1)
    c.setTitle(f"Invoice {inv['invoice_number']}")
    c.setAuthor(inv["vendor_name"])
    pages = pages_for(inv)
    for i, page_lines in enumerate(pages):
        DRAW[inv["layout"]](c, inv, page_lines, first=(i == 0), last=(i == len(pages) - 1))
        c.showPage()
    c.save()
    print(f"wrote incoming/{inv['source_file']}.pdf · {len(pages)} page(s)")


def golden(inv) -> dict:
    line_sum = round(sum(row[3] for row in inv["lines"]), 2)
    return {
        "source_file": inv["source_file"],
        "vendor_layout": inv["layout"],
        "pages": len(pages_for(inv)),
        "invoice_number": inv["invoice_number"],
        "vendor_name": inv["vendor_name"],
        "invoice_date": inv["invoice_date"],
        "due_date": inv["due_date"],
        "currency": inv["currency"],
        "total": inv["total"],
        "line_sum": line_sum,
        "lines": [{"line_num": i, "description": d, "qty": q,
                   "unit_price": u, "line_total": t}
                  for i, (d, q, u, t) in enumerate(inv["lines"], start=1)],
        "expect_status": "quarantined" if inv["total"] is None else "landed",
        "expect_total_mismatch": inv["total"] is not None
        and abs(inv["total"] - line_sum) > 0.01,
        "expect_has_due_date": inv["due_date"] is not None,
    }


def main() -> None:
    INCOMING.mkdir(parents=True, exist_ok=True)
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    for inv in INVOICES:
        build(inv)
    GOLDEN.write_text(json.dumps([golden(i) for i in INVOICES], indent=1) + "\n")
    print(f"wrote golden/invoices.json · {len(INVOICES)} invoices")


if __name__ == "__main__":
    main()
