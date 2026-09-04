"""Generates every synthetic PDF/image/text fixture used by the test suite
in this directory. Run once before the other test scripts (they read from
tests/fixtures/), and again any time you want to regenerate them.

Usage (from anywhere):
    <backend-venv-python> backend/tests/generate_fixtures.py
"""
import os

import fitz  # PyMuPDF

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(TESTS_DIR)
FIX = os.path.join(TESTS_DIR, "fixtures")
SAMPLES = os.path.join(BACKEND_DIR, "app", "uploads")
os.makedirs(FIX, exist_ok=True)

ORACLE_HEADERS = [
    "SR No.", "Request No.", "Payment Type", "Mode Of Payment", "Vendor Name", "Branch", "Location",
    "Invoice No", "Invoice Date", "Due Date", "Amount", "Currency", "Exchange Rate",
    "MAWB/MBL_NUM", "HAWB/HBL_NUM", "Job Number",
]


def make_oracle_pdf(path, values: dict):
    row = [
        "1", values.get("request_no", "202607070"), "International", "Online",
        values.get("vendor_name", ""), values.get("branch", ""), values.get("location", ""),
        values.get("invoice_number", ""), values.get("invoice_date", ""), values.get("due_date", ""),
        str(values.get("amount", "")), values.get("currency", ""), str(values.get("exchange_rate", "")),
        values.get("mawb_mbl", ""), values.get("hawb_hbl", ""), values.get("job_number", ""),
    ]
    doc = fitz.open()
    page = doc.new_page(width=1400, height=200)
    page.insert_text((20, 30), "Payment Request Details", fontsize=12)
    col_x = [20, 60, 140, 230, 310, 470, 540, 630, 720, 810, 900, 950, 1010, 1090, 1190, 1280]
    top, row_h, fontsize = 60, 30, 7
    for i, h in enumerate(ORACLE_HEADERS):
        page.insert_text((col_x[i] + 2, top + 15), h, fontsize=fontsize)
    for i, v in enumerate(row):
        page.insert_text((col_x[i] + 2, top + row_h + 15), str(v), fontsize=fontsize)
    right_edge = col_x[-1] + 90
    for x in col_x + [right_edge]:
        page.draw_line((x, top), (x, top + row_h * 2), width=0.5)
    for y in (top, top + row_h, top + row_h * 2):
        page.draw_line((20, y), (right_edge, y), width=0.5)
    doc.save(path)
    doc.close()


def make_supporting_pdf(path, lines):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    y = 60
    for line in lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 20
    doc.save(path)
    doc.close()


def make_scanned_pdf(path, lines):
    """Renders text onto an image and embeds ONLY the image (no text layer) - a genuine scanned-PDF simulation."""
    tmp = fitz.open()
    tmp_page = tmp.new_page(width=595, height=842)
    y = 60
    for line in lines:
        tmp_page.insert_text((50, y), line, fontsize=13)
        y += 24
    pix = tmp_page.get_pixmap(matrix=fitz.Matrix(2, 2))
    img_bytes = pix.tobytes("png")
    tmp.close()

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=img_bytes)
    doc.save(path)
    doc.close()


def main():
    perfect_oracle = dict(
        vendor_name="GLOBAL FREIGHT SOLUTIONS", branch="Karachi", location="Karachi Office",
        invoice_number="GFS-INV-1001/27", invoice_date="10-AUG-2026", due_date="25-AUG-2026",
        amount=50000, currency="PKR", exchange_rate=1, mawb_mbl="111-22223333", hawb_hbl="HAWB100200",
        job_number="JOB-1001",
    )
    make_oracle_pdf(f"{FIX}/t1_oracle.pdf", perfect_oracle)
    make_supporting_pdf(f"{FIX}/t1_invoice.pdf", [
        "Commercial Invoice", "Vendor: GLOBAL FREIGHT SOLUTIONS", "Branch Location: Karachi",
        "Invoice No: GFS-INV-1001/27", "Invoice Date: 10-AUG-2026", "Due Date: 25-AUG-2026",
        "Total Amount: 50,000.00 PKR", "Exchange Rate: 1", "MBL No: 111-22223333",
        "HAWB No: HAWB100200", "Job Number: JOB-1001",
    ])

    make_oracle_pdf(f"{FIX}/t2_oracle.pdf", perfect_oracle)
    make_supporting_pdf(f"{FIX}/t2_invoice.pdf", [
        "Commercial Invoice", "Vendor: DIFFERENT VENDOR NAME LTD", "Branch Location: Karachi",
        "Invoice No: GFS-INV-1001/27", "Invoice Date: 10-AUG-2026", "Due Date: 25-AUG-2026",
        "Total Amount: 50,000.00 PKR", "Exchange Rate: 1", "MBL No: 111-22223333",
        "HAWB No: HAWB100200", "Job Number: JOB-1001",
    ])

    make_oracle_pdf(f"{FIX}/t3_oracle.pdf", perfect_oracle)
    make_supporting_pdf(f"{FIX}/t3_invoice.pdf", [
        "Commercial Invoice", "Vendor: GLOBAL FREIGHT SOLUTIONS", "Invoice No: GFS-INV-9999/27",
        "Invoice Date: 10-AUG-2026", "Due Date: 25-AUG-2026", "Total Amount: 50,000.00 PKR",
        "MBL No: 111-22223333", "HAWB No: HAWB100200", "Job Number: JOB-1001",
    ])

    make_oracle_pdf(f"{FIX}/t4_oracle.pdf", perfect_oracle)
    make_supporting_pdf(f"{FIX}/t4_invoice.pdf", [
        "Commercial Invoice", "Vendor: GLOBAL FREIGHT SOLUTIONS", "Invoice No: GFS-INV-1001/27",
        "Invoice Date: 10-AUG-2026", "Due Date: 25-AUG-2026", "Total Amount: 63,200.00 PKR",
        "MBL No: 111-22223333", "HAWB No: HAWB100200", "Job Number: JOB-1001",
    ])

    make_oracle_pdf(f"{FIX}/t5_oracle.pdf", perfect_oracle)
    make_supporting_pdf(f"{FIX}/t5_invoice.pdf", [
        "Commercial Invoice", "Vendor: GLOBAL FREIGHT SOLUTIONS", "Invoice Date: 10-AUG-2026",
        "Due Date: 25-AUG-2026", "Total Amount: 50,000.00 PKR", "MBL No: 111-22223333",
        "HAWB No: HAWB100200", "Job Number: JOB-1001",
    ])

    make_oracle_pdf(f"{FIX}/t6_oracle.pdf", perfect_oracle)
    make_supporting_pdf(f"{FIX}/t6_doc1.pdf", ["Debit Note", "Vendor: GLOBAL FREIGHT SOLUTIONS", "Total Amount: 50,000.00 PKR"])
    make_supporting_pdf(f"{FIX}/t6_doc2.pdf", ["HBL Certificate", "Invoice No: GFS-INV-1001/27", "HBL No: HAWB100200"])

    make_scanned_pdf(f"{FIX}/t7_scanned_invoice.pdf", [
        "Commercial Invoice", "Vendor: GLOBAL FREIGHT SOLUTIONS", "Invoice No: GFS-INV-1001/27",
        "Invoice Date: 10-AUG-2026", "Total Amount: 50000.00 PKR",
    ])

    make_supporting_pdf(f"{FIX}/t_format_invoice.pdf", [
        "Commercial Invoice", "Vendor: global freight solutions", "Invoice No: GFS-INV-1001/27",
        "Invoice Date: 2026-08-10", "Total Amount: 50000",
    ])

    # perfect_oracle's hawb_hbl is "HAWB100200" - doc1 agrees, doc2 doesn't.
    make_oracle_pdf(f"{FIX}/t_conflict_oracle.pdf", perfect_oracle)
    make_supporting_pdf(f"{FIX}/t_conflict_doc1.pdf", ["HAWB Certificate A", "HAWB No: HAWB100200"])
    make_supporting_pdf(f"{FIX}/t_conflict_doc2.pdf", ["HAWB Certificate B", "HAWB No: HAWB999999"])

    # A GENUINE conflict: Oracle's value matches NEITHER supporting document
    # (unlike t_conflict_* above, where one of them is actually correct).
    conflict2_oracle = dict(perfect_oracle)
    conflict2_oracle["hawb_hbl"] = "HAWB555555"
    make_oracle_pdf(f"{FIX}/t_conflict2_oracle.pdf", conflict2_oracle)
    make_supporting_pdf(f"{FIX}/t_conflict2_doc1.pdf", ["HAWB Certificate A", "HAWB No: HAWB111111"])
    make_supporting_pdf(f"{FIX}/t_conflict2_doc2.pdf", ["HAWB Certificate B", "HAWB No: HAWB222222"])

    # Real US-invoice layout (from an actual AIR 7 SEAS invoice/MAWB pair):
    # amount/currency shown only via a bare "$" (never the word "USD"),
    # "Invoice #:" (hash, not "No"/"Number"), a month-first "Jul 30, 2026"
    # due date, a bare "Total:" (not "Total Amount"), and an MAWB number
    # printed "176 - 64706530" (space-hyphen-space) with no clean label at
    # all on the AWB form itself.
    us_invoice_oracle = dict(
        vendor_name="AIR 7 SEAS TRANSPORT LOGISTICS INC", branch="Karachi", location="Karachi Office",
        invoice_number="A7SA26-6041", invoice_date="30-JUN-2026", due_date="30-JUL-2026",
        amount=410, currency="USD", exchange_rate=1, mawb_mbl="176-64706530", hawb_hbl="N/A",
        job_number="N/A",
    )
    make_oracle_pdf(f"{FIX}/t_usd_oracle.pdf", us_invoice_oracle)
    make_supporting_pdf(f"{FIX}/t_usd_invoice.pdf", [
        "Invoice", "Bill To: Momentum Logistics Pvt Ltd",
        "Invoice #: A7SA26-6041",
        "Invoice", "Date:", "Jun 30, 2026",
        "Due Date: Jul 30, 2026",
        "MBL/MAWB # : 176 - 64706530",
        "DESCRIPTION OF CHARGES QTY UOM RATE AMOUN",
        "Air Freight, Normal cargo 1 Lumpsum 395.00 410.00",
        "T",
        "Amount In Words: Four Hundred Ten Dollars Only Sub Total: $410.0",
        "Total: $410.0",
    ])
    make_supporting_pdf(f"{FIX}/t_usd_mawb.pdf", [
        "176 ATL 64706530 176 - 64706530",
        "SHIPPER'S NAME AND ADDRESS", "Air 7 Seas Transport Logistics Inc",
        "CONSIGNEE'S NAME AND ADDRESS", "Momentum Logistics Pvt Ltd",
    ])

    # Real screenshots, rendered directly from the real Oracle samples in app/uploads/.
    for src_name, out_name, zoom in [
        ("Oracle_Payment_Request_202607070.pdf", "real_oracle_screenshot.png", 3),
        ("Oracle_Payment_Test.pdf", "seahawk_oracle_screenshot.png", 5),
    ]:
        src_path = os.path.join(SAMPLES, src_name)
        if os.path.exists(src_path):
            doc = fitz.open(src_path)
            pix = doc.load_page(0).get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            pix.save(f"{FIX}/{out_name}")
            doc.close()

    # Multi-row Oracle fixtures - SEA HAWK is deliberately the first/topmost
    # row: with no external ground truth to say which of several genuinely
    # different payment rows is "the" one being verified, the documented
    # rule is to use the first row, consistently across every field, and
    # never let a neighboring row's data leak in.
    rows = [
        ["1", "202600102", "Local", "Online", "SEA HAWK SHIPPING LINE", "Lahore", "Lahore Office", "SHS-JI-967/27", "28-JUL-2026", "10-AUG-2026", "36537", "PKR", "1", "N/A", "SDSE26070150", "SIJ-70/27"],
        ["2", "202600101", "Local", "Online", "TRANS POWER LOGISTICS", "Karachi", "Karachi Office", "TPL-INV-001", "01-JUL-2026", "15-JUL-2026", "50000", "PKR", "1", "N/A", "HAWB-AAA111", "JOB-AAA"],
        ["3", "202600103", "International", "Wire", "GLOBAL FREIGHT SOLUTIONS", "Karachi", "Karachi Office", "GFS-INV-777", "05-AUG-2026", "20-AUG-2026", "88000", "USD", "281.0", "MAWB-999", "HAWB-999", "JOB-CCC"],
    ]
    pdf = fitz.open()
    page = pdf.new_page(width=1400, height=280)
    page.insert_text((20, 30), "Payment Request Details (Multiple Rows)", fontsize=12)
    col_x = [20, 60, 140, 230, 310, 470, 540, 630, 720, 810, 900, 950, 1010, 1090, 1190, 1280]
    top, row_h, fontsize = 60, 30, 7
    right_edge = col_x[-1] + 90
    for i, h in enumerate(ORACLE_HEADERS):
        page.insert_text((col_x[i] + 2, top + 15), h, fontsize=fontsize)
    for r_idx, row in enumerate(rows):
        y = top + row_h * (r_idx + 1)
        for i, v in enumerate(row):
            page.insert_text((col_x[i] + 2, y + 15), str(v), fontsize=fontsize)
    for x in col_x + [right_edge]:
        page.draw_line((x, top), (x, top + row_h * (len(rows) + 1)), width=0.5)
    for row_i in range(len(rows) + 2):
        y = top + row_h * row_i
        page.draw_line((20, y), (right_edge, y), width=0.5)
    pdf.save(f"{FIX}/multirow_oracle.pdf")
    src = fitz.open(f"{FIX}/multirow_oracle.pdf")
    pix = src.load_page(0).get_pixmap(matrix=fitz.Matrix(4, 4))
    pix.save(f"{FIX}/multirow_oracle_screenshot.png")
    src.close()
    pdf.close()

    multi_text = (
        "Payment Request Details\n"
        "SR No. Request No. Payment Type Mode Of Payment Vendor Name Branch Location Invoice No Invoice Date Due Date Amount Currency Exchange Rate MAWB/MBL_NUM HAWB/HBL_NUM Job Number\n"
        "1 202600102 Local Online SEA HAWK SHIPPING LINE Lahore Lahore Office SHS-JI-967/27 28-JUL-2026 10-AUG-2026 36537 PKR 1 N/A SDSE26070150 SIJ-70/27\n"
        "2 202600101 Local Online TRANS POWER LOGISTICS Karachi Karachi Office TPL-INV-001 01-JUL-2026 15-JUL-2026 50000 PKR 1 N/A HAWB-AAA111 JOB-AAA\n"
        "3 202600103 International Wire GLOBAL FREIGHT SOLUTIONS Karachi Karachi Office GFS-INV-777 05-AUG-2026 20-AUG-2026 88000 USD 281.0 MAWB-999 HAWB-999 JOB-CCC"
    )
    with open(f"{FIX}/multirow_oracle_text.txt", "w", encoding="utf-8") as f:
        f.write(multi_text)

    # TEST 4 supporting doc: vendor with a "PAKISTAN" suffix, for the
    # never-auto-match-a-longer-name acceptance test.
    make_supporting_pdf(f"{FIX}/t4_supporting.pdf", [
        "Invoice", "Vendor: SEA HAWK SHIPPING LINE PAKISTAN", "Invoice No: SHS-JI-967/27", "Total Amount: 36537",
    ])

    print(f"Fixtures written to {FIX}")


if __name__ == "__main__":
    main()
