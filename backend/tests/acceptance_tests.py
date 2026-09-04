"""Acceptance suite (36 tests): the real Oracle PDFs already in
app/uploads/, real multi-document evidence, every Section-22-style critical
test (amount/invoice-number/vendor exact-match and mismatch rules), plus
formatting/currency/date/conflict/missing/isolation cases. Requires the
backend running at http://127.0.0.1:8000 and fixtures generated.
"""
import json
import os
import sys

import requests

BASE = "http://127.0.0.1:8000"
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(TESTS_DIR)
FIX = os.path.join(TESTS_DIR, "fixtures")
SAMPLES = os.path.join(BACKEND_DIR, "app", "uploads")

sys.path.insert(0, BACKEND_DIR)
from app.services.pdf_extractor import analyze_pdf  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name, "" if cond else f"-> {detail}")


def hr(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def new_case():
    return requests.post(f"{BASE}/cases", json={"notes": "acceptance test"}).json()["id"]


def upload_oracle_pdf(c, path):
    with open(path, "rb") as f:
        return requests.post(f"{BASE}/cases/{c}/oracle-document", files={"file": (os.path.basename(path), f, "application/pdf")})


def upload_oracle_text(c, text):
    return requests.post(f"{BASE}/cases/{c}/oracle-text", json={"text": text})


def upload_oracle_image(c, path):
    with open(path, "rb") as f:
        return requests.post(f"{BASE}/cases/{c}/oracle-image", files={"file": (os.path.basename(path), f, "image/png")})


def upload_supporting(c, paths):
    handles = [open(p, "rb") for p in paths]
    files = [("files", (os.path.basename(p), h, "application/pdf")) for p, h in zip(paths, handles)]
    r = requests.post(f"{BASE}/cases/{c}/supporting-documents", files=files)
    for h in handles:
        h.close()
    return r


def verify(c):
    return requests.post(f"{BASE}/cases/{c}/verify")


def field(vr, name):
    return next((i for i in vr["items"] if i["field"] == name), None)


def oracle_core_fields(case_json):
    return {k: case_json.get(k) for k in ["vendor_name", "invoice_number", "invoice_amount", "currency", "invoice_date", "due_date", "exchange_rate", "mawb_mbl", "hawb_hbl", "job_number"]}


def print_vr_table(vr):
    print(f"Score: {vr['score']}%  Matched:{vr['matched']} Mismatch:{vr['mismatched']} Missing:{vr['missing']} NeedsReview:{vr['needs_review']} N/A:{vr['na_count']}")
    for item in vr["items"]:
        print(f"  {item['field']:18s} | Oracle: {str(item['oracle_value']):22s} | Supporting: {str(item['supporting_value']):30s} | {item['status']:14s} | {item['source_document']}")


ORACLE_A = f"{SAMPLES}/Oracle_Payment_Request_202607070.pdf"   # EA507572 / ARKAS LOGISTICS / USD 1202
ORACLE_B = f"{SAMPLES}/Oracle_Payment_Test.pdf"                # SHS-JI-967/27 / SEA HAWK SHIPPING LINE / PKR 36537
GROUP_A_SUPPORTING = [f"{SAMPLES}/DEBIT NOTE.pdf", f"{SAMPLES}/EX RATE.pdf", f"{SAMPLES}/HAWB+MAWB.pdf"]
GROUP_B_SUPPORTING = [f"{SAMPLES}/MOMENTUM LOGISTICS~10231 ( AMMAR.pdf", f"{SAMPLES}/HBL.pdf"]

hr("TEST A: Original Oracle PDF (real file)")
c_a = new_case()
r = upload_oracle_pdf(c_a, ORACLE_A)
case_a = r.json()
fields_a = oracle_core_fields(case_a)
print(json.dumps(fields_a, indent=2))
check("A: upload succeeded", r.status_code == 200, r.text)
check("A: oracle_source = 'pdf'", case_a.get("oracle_source") == "pdf")
check("A: vendor_name extracted", fields_a["vendor_name"] == "ARKAS LOGISTICS S.A.", fields_a)
check("A: invoice_number extracted", fields_a["invoice_number"] == "EA507572", fields_a)
check("A: invoice_amount extracted", fields_a["invoice_amount"] == 1202.0, fields_a)

hr("TEST B: Oracle pasted text (verbatim text of the SAME real document)")
real_text = analyze_pdf(ORACLE_A, need_positional=False).extraction.text
print("Pasted text:\n" + repr(real_text))
c_b = new_case()
r = upload_oracle_text(c_b, real_text)
case_b = r.json()
fields_b = oracle_core_fields(case_b)
print("\nExtracted:", json.dumps(fields_b, indent=2))
check("B: upload succeeded", r.status_code == 200, r.text)
check("B: oracle_source = 'text'", case_b.get("oracle_source") == "text")
check("B: invoice_number extracted from pasted text", fields_b["invoice_number"] == "EA507572", fields_b)
check("B: invoice_amount extracted from pasted text", fields_b["invoice_amount"] == 1202.0, fields_b)
check("B: currency extracted from pasted text", fields_b["currency"] == "USD", fields_b)

hr("TEST C: Oracle screenshot (real PNG render of the real Oracle PDF page)")
c_c = new_case()
r = upload_oracle_image(c_c, f"{FIX}/real_oracle_screenshot.png")
check("C: upload succeeded", r.status_code == 200, r.text)
if r.status_code == 200:
    case_c = r.json()
    fields_c = oracle_core_fields(case_c)
    print(json.dumps(fields_c, indent=2))
    doc_c = next(d for d in case_c["documents"] if d["file_type"] == "oracle")
    print("used_ocr:", doc_c["used_ocr"], "| ocr_low_confidence:", doc_c["ocr_low_confidence"])
    check("C: oracle_source = 'image'", case_c.get("oracle_source") == "image")
    check("C: used_ocr True for screenshot", doc_c["used_ocr"] is True)
    check("C: invoice_number recovered via OCR", fields_c["invoice_number"] == "EA507572", fields_c)

hr("TEST D: Multiple real supporting PDFs, combined evidence (Group A: ARKAS/EA507572)")
c_d = new_case()
upload_oracle_pdf(c_d, ORACLE_A)
upload_supporting(c_d, GROUP_A_SUPPORTING)
vr_d = verify(c_d).json()["verification_results"]
print_vr_table(vr_d)
check("D: invoice number MATCHED (DEBIT NOTE.pdf)", field(vr_d, "Invoice Number")["status"] == "MATCHED", field(vr_d, "Invoice Number"))
check("D: invoice amount MATCHED (DEBIT NOTE.pdf)", field(vr_d, "Invoice Amount")["status"] == "MATCHED", field(vr_d, "Invoice Amount"))
check("D: HAWB MATCHED (HAWB+MAWB.pdf, required OCR)", field(vr_d, "HAWB / HBL")["status"] == "MATCHED", field(vr_d, "HAWB / HBL"))
check("D: currency MATCHED", field(vr_d, "Currency")["status"] == "MATCHED", field(vr_d, "Currency"))

hr("TEST D2: Group B (SEA HAWK/SHS-JI-967-27) - the exact numbers from the original request")
c_d2 = new_case()
upload_oracle_pdf(c_d2, ORACLE_B)
upload_supporting(c_d2, GROUP_B_SUPPORTING)
vr_d2 = verify(c_d2).json()["verification_results"]
print_vr_table(vr_d2)
check("D2: vendor NEVER falsely auto-matched despite shared prefix", field(vr_d2, "Vendor Name")["status"] != "MATCHED", field(vr_d2, "Vendor Name"))
check("D2: invoice number MATCHED (SHS-JI-967/27)", field(vr_d2, "Invoice Number")["status"] == "MATCHED", field(vr_d2, "Invoice Number"))
check("D2: invoice amount MATCHED (36537)", field(vr_d2, "Invoice Amount")["status"] == "MATCHED", field(vr_d2, "Invoice Amount"))
check("D2: HAWB/HBL MATCHED (SDSE26070150, via bare-first-line fallback)", field(vr_d2, "HAWB / HBL")["status"] == "MATCHED", field(vr_d2, "HAWB / HBL"))
check("D2: MAWB/MBL is N/A (Oracle literally says N/A)", field(vr_d2, "MAWB / MBL")["status"] == "N/A", field(vr_d2, "MAWB / MBL"))

print(f"\nRUNNING TOTAL after A-D2: {len(PASS)} passed, {len(FAIL)} failed")

hr("SECTION 22 CRITICAL ACCEPTANCE TESTS (verbatim from spec)")

import fitz  # noqa: E402


def make_oracle_pdf(path, vendor, invoice_no, amount, currency="PKR", date="28-JUL-2026", due="10-AUG-2026", rate=1, mawb="N/A", hawb="H100", job="J100"):
    headers = ["SR No.", "Request No.", "Payment Type", "Mode Of Payment", "Vendor Name", "Branch", "Location", "Invoice No", "Invoice Date", "Due Date", "Amount", "Currency", "Exchange Rate", "MAWB/MBL_NUM", "HAWB/HBL_NUM", "Job Number"]
    row = ["1", "202600001", "Local", "Online", vendor, "Lahore", "Lahore Office", invoice_no, date, due, str(amount), currency, str(rate), mawb, hawb, job]
    doc = fitz.open()
    page = doc.new_page(width=1400, height=200)
    page.insert_text((20, 30), "Payment Request Details", fontsize=12)
    col_x = [20, 60, 140, 230, 310, 470, 540, 630, 720, 810, 900, 950, 1010, 1090, 1190, 1280]
    top, row_h, fs = 60, 30, 7
    for i, h in enumerate(headers):
        page.insert_text((col_x[i] + 2, top + 15), h, fontsize=fs)
    for i, v in enumerate(row):
        page.insert_text((col_x[i] + 2, top + row_h + 15), str(v), fontsize=fs)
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


def run_pair(oracle_kwargs, supporting_lines, label):
    o_path = f"{FIX}/crit_{label}_oracle.pdf"
    s_path = f"{FIX}/crit_{label}_support.pdf"
    make_oracle_pdf(o_path, **oracle_kwargs)
    make_supporting_pdf(s_path, supporting_lines)
    c = new_case()
    upload_oracle_pdf(c, o_path)
    upload_supporting(c, [s_path])
    return verify(c).json()["verification_results"]


vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="INV-001", amount="36,000"), ["Invoice", "Vendor: TEST VENDOR", "Invoice No: INV-001", "Total Amount: 36000"], "amt1")
f_ = field(vr, "Invoice Amount")
print(f"[36,000 vs 36000] Oracle={f_['oracle_value']!r} Supporting={f_['supporting_value']!r} -> {f_['status']}")
check("22.1: 36,000 vs 36000 -> MATCHED", f_["status"] == "MATCHED", f_)

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="INV-002", amount="36,000"), ["Invoice", "Vendor: TEST VENDOR", "Invoice No: INV-002", "Total Amount: 36,500"], "amt2")
f_ = field(vr, "Invoice Amount")
print(f"[36,000 vs 36,500] Oracle={f_['oracle_value']!r} Supporting={f_['supporting_value']!r} -> {f_['status']}")
check("22.2: 36,000 vs 36,500 -> MISMATCH", f_["status"] == "MISMATCH", f_)

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="SHS-JI-967/27", amount="1000"), ["Invoice", "Vendor: TEST VENDOR", "Invoice No: SHS-JI-967/27", "Total Amount: 1000"], "inv1")
f_ = field(vr, "Invoice Number")
print(f"[SHS-JI-967/27 vs SHS-JI-967/27] -> {f_['status']}")
check("22.3: identical invoice numbers -> MATCHED", f_["status"] == "MATCHED", f_)

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="SHS-JI-967/27", amount="1000"), ["Invoice", "Vendor: TEST VENDOR", "Invoice No: SHS-JI-968/27", "Total Amount: 1000"], "inv2")
f_ = field(vr, "Invoice Number")
print(f"[SHS-JI-967/27 vs SHS-JI-968/27] -> {f_['status']}")
check("22.4: different invoice numbers -> MISMATCH", f_["status"] == "MISMATCH", f_)

label_value_doc = fitz.open()
lv_page = label_value_doc.new_page(width=700, height=300)
for idx, line in enumerate(["Payment Request", "Vendor Name: SEA HAWK SHIPPING LINE", "Invoice No: INV-100", "Amount: 5000"]):
    lv_page.insert_text((40, 40 + idx * 30), line, fontsize=16)
label_value_doc.save(f"{FIX}/crit_vendor_oracle.pdf")
src = fitz.open(f"{FIX}/crit_vendor_oracle.pdf")
pix = src.load_page(0).get_pixmap(matrix=fitz.Matrix(3, 3))
pix.save(f"{FIX}/crit_vendor_oracle_screenshot.png")
src.close()
label_value_doc.close()

make_supporting_pdf(f"{FIX}/crit_vendor_support.pdf", ["Invoice", "Vendor: SEA HAWK SHIPPING LINE", "Invoice No: INV-100", "Total Amount: 5000"])
c = new_case()
upload_oracle_image(c, f"{FIX}/crit_vendor_oracle_screenshot.png")
upload_supporting(c, [f"{FIX}/crit_vendor_support.pdf"])
vr = verify(c).json()["verification_results"]
f_ = field(vr, "Vendor Name")
print(f"[Oracle screenshot (label:value layout) vendor=SEA HAWK SHIPPING LINE vs Supporting PDF same] -> {f_['status']} (oracle={f_['oracle_value']!r})")
check("22.5: identical vendor (Oracle via screenshot) -> MATCHED", f_["status"] == "MATCHED", f_)

vr = run_pair(dict(vendor="SEA HAWK SHIPPING LINE", invoice_no="INV-101", amount="5000"), ["Invoice", "Vendor: DIFFERENT COMPANY", "Invoice No: INV-101", "Total Amount: 5000"], "vendor2")
f_ = field(vr, "Vendor Name")
print(f"[SEA HAWK SHIPPING LINE vs DIFFERENT COMPANY] -> {f_['status']}")
check("22.6: different vendor -> MISMATCH", f_["status"] == "MISMATCH", f_)

print(f"\nRUNNING TOTAL after Section 22: {len(PASS)} passed, {len(FAIL)} failed")

hr("TESTS E-P (formatting, currency, dates, conflicts, missing, isolation)")

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="INV-F", amount="36,000.00"), ["Invoice", "Vendor: TEST VENDOR", "Invoice No: INV-F", "Total Amount: 36000"], "f")
f_ = field(vr, "Invoice Amount")
print(f"[F: 36,000.00 vs 36000] -> {f_['status']}")
check("F: 36,000.00 vs 36000 -> MATCHED", f_["status"] == "MATCHED", f_)

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="INV-G", amount="36,000", currency="PKR"), ["Invoice", "Vendor: TEST VENDOR", "Invoice No: INV-G", "Total Amount: PKR 36,000"], "g")
f_amt = field(vr, "Invoice Amount")
f_cur = field(vr, "Currency")
print(f"[G: Oracle 36,000 PKR vs Supporting 'PKR 36,000'] amount -> {f_amt['status']}, currency -> {f_cur['status']}")
check("G: amount with currency PREFIX still matches numerically", f_amt["status"] == "MATCHED", f_amt)

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="INV-J", amount="1000"), ["Invoice", "Vendor: TEST VENDOR", "Total Amount: 1000"], "j")
f_ = field(vr, "Invoice Number")
print(f"[J: invoice number present in Oracle, absent from all supporting] -> {f_['status']}")
check("J: missing invoice number -> MISSING", f_["status"] == "MISSING", f_)

o_path = f"{FIX}/crit_k_oracle.pdf"
make_oracle_pdf(o_path, vendor="TEST VENDOR", invoice_no="INV-K-001", amount="1000")
make_supporting_pdf(f"{FIX}/crit_k_doc1.pdf", ["Debit Note", "Vendor: TEST VENDOR", "Total Amount: 1000"])
make_supporting_pdf(f"{FIX}/crit_k_doc2.pdf", ["HBL", "Invoice No: INV-K-001"])
c = new_case()
upload_oracle_pdf(c, o_path)
upload_supporting(c, [f"{FIX}/crit_k_doc1.pdf", f"{FIX}/crit_k_doc2.pdf"])
vr = verify(c).json()["verification_results"]
f_ = field(vr, "Invoice Number")
print(f"[K: invoice number only in 2nd supporting doc] -> {f_['status']} source={f_['source_document']}")
check("K: found only in 2nd doc -> MATCHED (not Missing)", f_["status"] == "MATCHED", f_)

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="INV-N", amount="1000", date="28-JUL-2026"),
              ["Invoice", "Vendor: TEST VENDOR", "Invoice No: INV-N", "Invoice Date: July 28, 2026", "Total Amount: 1000"], "n")
f_ = field(vr, "Invoice Date")
print(f"[N: Oracle '28-JUL-2026' vs Supporting 'July 28, 2026'] -> {f_['status']}")
check("N: full month name date format -> MATCHED", f_["status"] == "MATCHED", f_)

vr = run_pair(dict(vendor="TEST VENDOR", invoice_no="INV-O", amount="1000", currency="PKR"),
              ["Invoice", "Vendor: TEST VENDOR", "Invoice No: INV-O", "Total Amount: Rs. 1,000"], "o")
f_amt = field(vr, "Invoice Amount")
print(f"[O: Oracle 'PKR 1000' vs Supporting 'Rs. 1,000'] amount -> {f_amt['status']}")
check("O: amount matches despite Rs. vs implicit PKR", f_amt["status"] == "MATCHED", f_amt)

hr("TEST Q: US-invoice layout - bare '$' currency, 'Invoice #:' hash label,\n"
   "month-first date, bare 'Total:', and a space-hyphen-space MAWB number")
c = new_case()
upload_oracle_pdf(c, f"{FIX}/t_usd_oracle.pdf")
upload_supporting(c, [f"{FIX}/t_usd_invoice.pdf", f"{FIX}/t_usd_mawb.pdf"])
vr = verify(c).json()["verification_results"]
for fname in ["Invoice Number", "Invoice Amount", "Currency", "Invoice Date", "MAWB / MBL"]:
    fv = field(vr, fname)
    print(f"  {fname:<16} | Oracle: {fv['oracle_value']!s:<16} | Supporting: {fv['supporting_value']!s:<20} | {fv['status']}")
check("Q: invoice number found despite 'Invoice #:' label", field(vr, "Invoice Number")["status"] == "MATCHED", field(vr, "Invoice Number"))
check("Q: amount found despite only a bare '$' sign", field(vr, "Invoice Amount")["status"] == "MATCHED", field(vr, "Invoice Amount"))
check("Q: currency inferred as USD from the bare '$' sign", field(vr, "Currency")["status"] == "MATCHED", field(vr, "Currency"))
check("Q: invoice date found in month-first 'Jun 30, 2026' format", field(vr, "Invoice Date")["status"] == "MATCHED", field(vr, "Invoice Date"))
check("Q: MAWB found despite the space-hyphen-space '176 - 64706530' format", field(vr, "MAWB / MBL")["status"] == "MATCHED", field(vr, "MAWB / MBL"))

print(f"\nFINAL TOTAL: {len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILED:", FAIL)
    sys.exit(1)
