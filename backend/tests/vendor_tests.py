"""Vendor-extraction suite (25 tests, TEST 1-6 from the vendor-extraction
requirement): same Oracle payment supplied as PDF / pasted text / screenshot
must all produce the same vendor_name, never silently guessed and never
lost to Missing just because the source wasn't a PDF. Requires the backend
running at http://127.0.0.1:8000 and fixtures generated.
"""
import json
import os
import sys

import fitz
import requests

BASE = "http://127.0.0.1:8000"
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(TESTS_DIR)
FIX = os.path.join(TESTS_DIR, "fixtures")
SAMPLES = os.path.join(BACKEND_DIR, "app", "uploads")

sys.path.insert(0, BACKEND_DIR)
from app.services.pdf_extractor import analyze_pdf  # noqa: E402
from app.services.document_parser import _find_vendor, parse_supporting_document, _token_or_none, _looks_like_bare_company_name, parse_oracle_document_from_text  # noqa: E402
from app.services.verification import normalize_vendor, is_empty_or_na  # noqa: E402
from app.services.text_utils import parse_numeric_amount  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name, "" if cond else f"-> {detail}")


def hr(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def new_case():
    return requests.post(f"{BASE}/cases", json={"notes": "vendor extraction test"}).json()["id"]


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


ORACLE_SEAHAWK = f"{SAMPLES}/Oracle_Payment_Test.pdf"

hr("TEST 1: Original Oracle PDF - Vendor = SEA HAWK SHIPPING LINE")
c1 = new_case()
r = upload_oracle_pdf(c1, ORACLE_SEAHAWK)
case1 = r.json()
print("Extracted vendor_name:", repr(case1.get("vendor_name")))
check("T1: upload succeeded", r.status_code == 200, r.text)
check("T1: vendor extracted exactly", case1.get("vendor_name") == "SEA HAWK SHIPPING LINE", case1.get("vendor_name"))

hr("TEST 2: Equivalent Oracle screenshot - Vendor = SEA HAWK SHIPPING LINE")
c2 = new_case()
r = upload_oracle_image(c2, f"{FIX}/seahawk_oracle_screenshot.png")
case2 = r.json()
print("Extracted vendor_name:", repr(case2.get("vendor_name")))
check("T2: upload succeeded", r.status_code == 200, r.text)
check("T2: vendor extracted exactly via OCR coordinates", case2.get("vendor_name") == "SEA HAWK SHIPPING LINE", case2.get("vendor_name"))
check("T2: oracle_source is 'image'", case2.get("oracle_source") == "image")

hr("TEST 3: Equivalent Oracle pasted text - Vendor = SEA HAWK SHIPPING LINE")
real_text = analyze_pdf(ORACLE_SEAHAWK, need_positional=False).extraction.text
c3 = new_case()
r = upload_oracle_text(c3, real_text)
case3 = r.json()
print("Extracted vendor_name:", repr(case3.get("vendor_name")))
check("T3: upload succeeded", r.status_code == 200, r.text)
check("T3: vendor extracted exactly via row reconstruction", case3.get("vendor_name") == "SEA HAWK SHIPPING LINE", case3.get("vendor_name"))
check("T3: oracle_source is 'text'", case3.get("oracle_source") == "text")

hr("Cross-check: PDF / screenshot / pasted-text extract the SAME structured data")
for f_ in ["invoice_number", "invoice_amount", "currency", "invoice_date"]:
    v1, v2, v3 = case1.get(f_), case2.get(f_), case3.get(f_)
    print(f"  {f_}: pdf={v1!r} screenshot={v2!r} text={v3!r}")
    check(f"Cross-check: {f_} matches across PDF vs screenshot", v1 == v2, (v1, v2))

hr("TEST 4: Oracle screenshot vendor vs supporting 'SEA HAWK SHIPPING LINE PAKISTAN'")
c4 = new_case()
upload_oracle_image(c4, f"{FIX}/seahawk_oracle_screenshot.png")
upload_supporting(c4, [f"{FIX}/t4_supporting.pdf"])
vr4 = verify(c4).json()["verification_results"]
v_item = field(vr4, "Vendor Name")
print(f"Oracle vendor: {v_item['oracle_value']!r} | Supporting: {v_item['supporting_value']!r} | Status: {v_item['status']}")
check("T4: Oracle vendor was actually extracted (not blank)", v_item["oracle_value"] not in (None, "", "N/A"), v_item)
check("T4: result is NEEDS_REVIEW or MISMATCH, never MISSING", v_item["status"] in ("NEEDS_REVIEW", "MISMATCH"), v_item)
check("T4: result is specifically NOT silently MATCHED", v_item["status"] != "MATCHED", v_item)

hr("TEST 5: Oracle screenshot with MULTIPLE rows - correct row, not header/neighbor")
c5 = new_case()
r = upload_oracle_image(c5, f"{FIX}/multirow_oracle_screenshot.png")
case5 = r.json()
print("Extracted:", json.dumps({k: case5.get(k) for k in ["vendor_name", "invoice_number", "invoice_amount", "currency"]}, indent=2))
check("T5: vendor is the target row's vendor", case5.get("vendor_name") == "SEA HAWK SHIPPING LINE", case5.get("vendor_name"))
check("T5: vendor is NOT the header text", case5.get("vendor_name") not in ("Vendor Name", "Name", None), case5.get("vendor_name"))
check("T5: vendor is NOT a neighboring row's vendor", case5.get("vendor_name") not in ("TRANS POWER LOGISTICS", "GLOBAL FREIGHT SOLUTIONS"), case5.get("vendor_name"))
check("T5: invoice number belongs to the SAME row as vendor", case5.get("invoice_number") == "SHS-JI-967/27", case5.get("invoice_number"))
check("T5: amount belongs to the SAME row as vendor", case5.get("invoice_amount") == 36537.0, case5.get("invoice_amount"))

hr("TEST 6: Oracle pasted text with MULTIPLE payment records - correct record selected")
with open(f"{FIX}/multirow_oracle_text.txt", "r", encoding="utf-8") as f:
    multi_text = f.read()
c6 = new_case()
r = upload_oracle_text(c6, multi_text)
case6 = r.json()
print("Extracted:", json.dumps({k: case6.get(k) for k in ["vendor_name", "invoice_number", "invoice_amount", "currency", "hawb_hbl", "job_number"]}, indent=2))
check("T6: vendor is the target record's vendor", case6.get("vendor_name") == "SEA HAWK SHIPPING LINE", case6.get("vendor_name"))
check("T6: invoice number is from the SAME record", case6.get("invoice_number") == "SHS-JI-967/27", case6.get("invoice_number"))
check("T6: amount is from the SAME record (not a different record's amount)", case6.get("invoice_amount") == 36537.0, case6.get("invoice_amount"))
check("T6: HAWB is from the SAME record (not a neighboring record's HAWB)", case6.get("hawb_hbl") == "SDSE26070150", case6.get("hawb_hbl"))
check("T6: job number is from the SAME record", case6.get("job_number") == "SIJ-70/27", case6.get("job_number"))

hr("TEST 7: tab-delimited Oracle email body with a MIXED-CASE vendor name")
# Real bug: the row-reconstruction vendor scan assumed Oracle always
# renders the vendor name in pure ALL CAPS and stopped at the first
# lowercase letter, rejecting the WHOLE row (not just the vendor) for a
# vendor like "Linkinpartner Europe GmbH" - silently blanking vendor,
# branch, invoice number, and every field after them. The tab-delimited
# column structure Oracle's own emails/exports actually use is read
# directly instead, which works regardless of casing.
tab_text = (
    "Payment Request Details\n"
    "SR No.\t Request No.\t Payment Type\t Mode Of Payment\t Vendor Name\t Branch\t Location\t "
    "Invoice No\t Invoice Date\t Due Date\t Amount\t Currency\t Exchange Rate\t MAWB_MBL_NUM\t HAWB_HBL_NUM\t Job Number\n"
    "1\t 202608094\tInternational\tOnline\t Linkinpartner Europe GmbH\t Lahore\t Lahore Office\t "
    "239543\t 13-AUG-2026\t 13-SEP-2026\t 3103.2\t EUR\t 321.96\t HLCUHAM260798574\t OEHAM260702488\t SIJ-111/27\t \n"
    "Action History\n"
    "Num\t Action Date\t Action\t From\t To\t Details\n"
)
c7 = new_case()
r = upload_oracle_text(c7, tab_text)
case7 = r.json()
print("Extracted:", json.dumps({k: case7.get(k) for k in ["vendor_name", "branch_location", "invoice_number", "invoice_date", "due_date", "exchange_rate", "mawb_mbl", "hawb_hbl", "job_number"]}, indent=2))
check("T7: mixed-case vendor name extracted (not null)", case7.get("vendor_name") == "Linkinpartner Europe GmbH", case7.get("vendor_name"))
check("T7: branch_location extracted despite mixed-case vendor", case7.get("branch_location") == "Lahore (Lahore Office)", case7.get("branch_location"))
check("T7: invoice_number extracted despite mixed-case vendor", case7.get("invoice_number") == "239543", case7.get("invoice_number"))
check("T7: invoice_date is the ROW's date, not some other date in the text", case7.get("invoice_date") == "13-AUG-2026", case7.get("invoice_date"))
check("T7: due_date extracted", case7.get("due_date") == "13-SEP-2026", case7.get("due_date"))
check("T7: exchange_rate extracted", case7.get("exchange_rate") == 321.96, case7.get("exchange_rate"))
check("T7: job_number extracted WITHOUT trailing garbage from the next section", case7.get("job_number") == "SIJ-111/27", case7.get("job_number"))

hr("TEST 8: code-review finding - the loosest 'bare city name found ANYWHERE\n"
   "in the text' branch_location fallback must stay OFF for OCR'd (strict)\n"
   "content, per this module's own documented policy, not just for real PDFs")
from app.services.document_parser import parse_supporting_document  # noqa: E402

# No "Branch"/"Branch Location" label, no labelled "Destination:" either -
# only a bare city name buried in unrelated OCR'd noise text.
ocr_noise_text = "SHIPPING NOTICE\nRandom OCR garbage mentioning Lahore in passing.\nNo real destination field here.\n"
fields_strict = parse_supporting_document(ocr_noise_text, [], "scan.pdf", used_ocr=True)
check("T8: a bare city name found ANYWHERE in OCR'd text is NOT used as branch_location (OCR noise risk)", fields_strict.branch_location is None, fields_strict.branch_location)

fields_not_strict = parse_supporting_document(ocr_noise_text, [], "scan.pdf", used_ocr=False)
check("T8: the SAME bare city name IS still used for a real (non-OCR) PDF - the fallback itself still works", fields_not_strict.branch_location is not None, fields_not_strict.branch_location)

# A LABELLED "Destination:" match, by contrast, stays trusted even for
# OCR'd content - it isn't the loose "search anywhere" heuristic.
ocr_labelled_text = "SHIPPING NOTICE\nDestination: Lahore\n"
fields_strict_labelled = parse_supporting_document(ocr_labelled_text, [], "scan.pdf", used_ocr=True)
check("T8: an explicitly LABELLED 'Destination:' match still works even for OCR'd content", fields_strict_labelled.branch_location is not None, fields_strict_labelled.branch_location)

hr("TEST 9: a real Bangladesh->Pakistan invoice - the CUSTOMER's name sits at\n"
   "the very top with NO 'Bill To' heading at all (only a 'Customer ID' label\n"
   "a couple lines below it), and the REAL vendor's name is bled together\n"
   "with a bank SWIFT code in the beneficiary details near the bottom")
REAL_SEKO_INVOICE = """INVOICE 00030866
Page 1 of 1
BIN #:
LEGACY REF.S03313399
MOMENTUM LOGISTICS (PVT.) LTD INVOICE DATE10-Aug-26
92CC 02ND FLOOR EX PARK VIEW
CUSTOMER IDMOMENLOGPK
DHA PAHSE 8
SHIPMENTS03313399
LAHORE PB 54000
PAKISTAN REGISTRATION #8989878-3
DUE DATE09-Sep-26
TERMS30 days from Inv. Date
CONSOL NUMBERC01974956
CHARGES
DESCRIPTION VAT IN USD CHARGES IN USD
International Freight 286.90
TOTAL USD 286.90
Transfer Funds To: Address:
Bank SWIFTONEBBDDH003 SEKO FREIGHT FORWARDING (BANGLADESH) CO LTD
5, MOHAKHALI C/A, PARAGON HOUSE, 4TH FLOOR (NORTH
Account0021160000241 DHAKA 1212
ONE BANK PLC BANGLADESH
"""
lines9 = [l.strip() for l in REAL_SEKO_INVOICE.splitlines() if l.strip()]
flat9 = " ".join(lines9)
vendor9 = _find_vendor(lines9, flat9, strict=False)
check("T9: 'MOMENTUM LOGISTICS' (the customer, no 'Bill To' label at all) is NOT returned as the vendor", vendor9 != "MOMENTUM LOGISTICS (PVT.) LTD", vendor9)
check("T9: the REAL vendor ('SEKO FREIGHT FORWARDING...') is recovered from behind the bled-in 'Bank SWIFTONEBBDDH003' SWIFT code", vendor9 is not None and "SEKO" in vendor9.upper(), vendor9)

oracle_vendor9 = "SEKO FREIGHT FORWARDING (BANGLADESH) COMPANY LIMITED"
check("T9: Oracle's 'COMPANY LIMITED' and the invoice's own 'CO LTD' abbreviation normalize to the exact same vendor", normalize_vendor(oracle_vendor9) == normalize_vendor(vendor9), (normalize_vendor(oracle_vendor9), normalize_vendor(vendor9)))

hr("TEST 10: a real SPEDICON invoice - the amount column header is 'AMOUNT\n"
   "RS.' (a currency suffix diluting the fuzzy match below threshold), its\n"
   "value sits ONE ROW BELOW the header (not beside it), and a '$200' figure\n"
   "elsewhere on the same line is only the EX.RATE calculation basis, not\n"
   "the real (PKR) amount actually being invoiced")
REAL_SPEDICON_TEXT = """SPEDICON FREIGHT AND LOGISTICS
Office # 320,3rd Floor Century Tower Kalma chowk ,Gulberg-II, Lahore.
Tel : 0300-4520126, Email : cus@spedicon-logistics.com
INVOICE
BL NO HWKHI2601145 INVOICE # SC453
Client MOMENTUM LOGISTICS PVT LTD Date 6-Aug-26
Shipper KAM HAN FOOTWEAR SOLUTIONS LTD REF # SC453
POL SHANGHAI Terms 0 - DAYS
Commodity STEEL TOE CAP Packages 100 PKGS
VESSEL EVER LIFTING / 064 Volume 2.9 CBM
CONTAINER TCKU7981922 Type BY SEA
S/Date 6-Aug-26 Freight COLLECT
PARTICULARS AMOUNT RS.
EX.RATE
ALL IN AGREED $200 281 56,200
FIFTY SIX THOUSAND TWO HUNDRED RUPEES ONLY 56,200
"""
REAL_SPEDICON_TABLES = [
    [
        [
            "BL NO HWKHI2601145\nClient MOMENTUM LOGISTICS PVT LTD\nShipper KAM HAN FOOTWEAR SOLUTIONS LTD\nPOL SHANGHAI\nCommodity STEEL TOE CAP\nVESSEL EVER LIFTING / 064\nCONTAINER TCKU7981922\nS/Date 6-Aug-26",
            "INVOICE # SC453\nDate 6-Aug-26\nREF # SC453\nTerms 0 - DAYS\nPackages 100 PKGS\nVolume 2.9 CBM\nType BY SEA\nFreight COLLECT",
        ],
    ],
    [
        ["PARTICULARS", "AMOUNT RS."],
        ["EX.RATE\nALL IN AGREED $200 281", "56,200"],
        ["FIFTY SIX THOUSAND TWO HUNDRED RUPEES ONLY", "56,200"],
    ],
]
fields10 = parse_supporting_document(REAL_SPEDICON_TEXT, REAL_SPEDICON_TABLES, "MOMENTUM INVOICE SC453.pdf", used_ocr=False, positional_pairs={})
check("T10: invoice_amount is the REAL PKR total (56,200) from the column BELOW the 'AMOUNT RS.' header, not the '$200' calculation basis on the header's own row", fields10.invoice_amount == 56200.0, fields10.invoice_amount)
check("T10: currency is PKR (explicit 'RUPEES ONLY' wording), not USD from the coincidental '$200' nearby", fields10.currency == "PKR", fields10.currency)
check("T10: invoice_date is found despite 'Date 6-Aug-26' having NO colon/dash separator at all", fields10.invoice_date == "6-Aug-26", fields10.invoice_date)

hr("TEST 11: a real Oracle export row - 'N-A' (hyphen, not slash) for an\n"
   "inapplicable field must be recognized as N/A, not compared as if it\n"
   "were a real (non-matching) MAWB value")
check("T11: _token_or_none (extraction-time) treats 'N-A' as inapplicable, same as 'N/A'", _token_or_none("N-A") is None, _token_or_none("N-A"))
check("T11: is_empty_or_na (verification-time) treats 'N-A' as inapplicable too", is_empty_or_na("N-A") is True, is_empty_or_na("N-A"))

hr("TEST 12: a real XIAMEN TRANS-CARRY debit note - a charges-table header\n"
   "row ('NO. | DESCRIPTION | QTY | UNIT | CUR | PRICE | AMOUNT | REMARK')\n"
   "only matches ONE of our tracked canonical fields ('AMOUNT'), a bank\n"
   "account number ending one line reads as adjacent to an unrelated\n"
   "currency code starting the NEXT line once flattened, and a same-line\n"
   "label ('Beneficiary') sits glued (no space) to a SECOND, embedded\n"
   "sub-label ('Customer:') right before the real company name")
REAL_XIAMEN_TABLES = [
    [
        ["NO.", "DESCRIPTION", "CREDIT\nDEBIT", "QTY", "UNIT", "CUR", "PRICE", "AMOUNT", "REMARK"],
        ["1", "Ocean Freight", "DEBIT", "1", "40HQ", "USD", "1900.00", "1900.00", ""],
        ["SUB TOTAL:", None, None, None, "USD 1900.00;", None, None, None, None],
    ],
]
REAL_XIAMEN_TEXT = """XIAMEN TRANS-CARRY LOGISTICS CO.,LTD
DEBIT NOTE
TO: MOMENTUM LOGISTICS PVT. LTD INVOICE DATE: 2026-08-10
INV NO.: TCSE2607-141 SHPT MODE: SEA EXPORT
NO. DESCRIPTION QTY UNIT CUR PRICE AMOUNT REMARK
1 Ocean Freight DEBIT 1 40HQ USD 1900.00 1900.00
SUB TOTAL: USD 1900.00;
PAYMENT INFORMATION:
Beneficiary Customer:Xiamen Trans-Carry Logistics Co.,Ltd
account with bank:Bank of China,Xiamen Huli Branch
USD Account：426088953022
CNY Account：431288921958
"""
fields12 = parse_supporting_document(REAL_XIAMEN_TEXT, REAL_XIAMEN_TABLES, "DEBIT NOTE---.pdf", used_ocr=False, positional_pairs={})
check("T12: invoice_amount is read from the header-row-below-value table even though 'AMOUNT' is the ONLY recognized header in its row (not 2+)", fields12.invoice_amount == 1900.0, fields12.invoice_amount)
check("T12: currency is USD (from the invoice's own charges line), not CNY from a bank account number flattened next to an unrelated currency label on the following line", fields12.currency == "USD", fields12.currency)

pdf_lines = [
    "XIAMEN TRANS-CARRY LOGISTICS CO.,LTD", "DEBIT NOTE",
    "PAYMENT INFORMATION:",
    "Beneficiary Customer:Xiamen Trans-Carry Logistics Co.,Ltd",
    "account with bank:Bank of China,Xiamen Huli Branch",
]
doc12 = fitz.open()
page12 = doc12.new_page(width=595, height=842)
y = 40
for line in pdf_lines:
    page12.insert_text((40, y), line, fontsize=9)
    y += 16
xiamen_pdf_path = f"{FIX}/xiamen_debit_note.pdf"
doc12.save(xiamen_pdf_path)
doc12.close()
positional12 = analyze_pdf(xiamen_pdf_path, need_positional=True).positional_pairs
check("T12: vendor_name is the clean company name, with the embedded 'Customer:' sub-label (glued, no space, to 'Beneficiary's captured value) stripped off", positional12.get("vendor_name") == "Xiamen Trans-Carry Logistics Co.,Ltd", positional12.get("vendor_name"))

hr("TEST 13: a real SkyBridge correspondence email - its own opening line\n"
   "('Please find the attached DN') must NOT be mistaken for a company\n"
   "name just because 'DN' (2-letter shorthand for 'Debit Note') happens\n"
   "to be ALL CAPS, satisfying the 2-cased-word check purely by accident")
check("T13: 'Please find the attached DN' is NOT accepted as a company name (DN is too short to count as real caps evidence)", _looks_like_bare_company_name("Please find the attached DN") is False, None)
check("T13: a REAL vendor name with a short all-caps word alongside longer ones still works ('SKYBRIDGE FREIGHT SOLUTIONS LLC (DUBAI)')", _looks_like_bare_company_name("SKYBRIDGE FREIGHT SOLUTIONS LLC (DUBAI)") is True, None)
check("T13: a REAL vendor name is unaffected ('AIR 7 SEAS Transport Logistics Inc')", _looks_like_bare_company_name("AIR 7 SEAS Transport Logistics Inc") is True, None)

hr("TEST 14: a real BTL GLOBAL debit note - the SAME document buying_rate.py\n"
   "was fixed for (TEST 18 there), but this is the SEPARATE, main\n"
   "invoice_amount extraction path: 'H B/L No ... Unit QTY Curr. Unit Price\n"
   "Debit Credit' then 'BTLGS26070020 OCEAN FREIGHT B/L 1 USD 2,250.00\n"
   "2,250.00' - the bare QTY '1' sitting directly before the 'USD' Curr.\n"
   "column was misread as if IT were a $1 amount, instead of the real\n"
   "2,250.00 total a few words later on the same line (or the standalone\n"
   "'DEBIT USD 2,250.00' summary line further down)")
REAL_BTL_TEXT = """BTL GLOBAL CO., LTD.
DEBIT NOTE
H B/L No Description Unit QTY Curr. Unit Price Debit Credit
BTLGS26070020 OCEAN FREIGHT B/L 1 USD 2,250.00 2,250.00
S u b T o t a l 2,250.00 0.00
DEBIT USD 2,250.00
"""
fields14 = parse_supporting_document(REAL_BTL_TEXT, [], "DEBIT NOTE.pdf", used_ocr=False, positional_pairs={})
check("T14: invoice_amount is the real 2,250.00 total, not the '1' QTY value that happened to sit right before the currency code", fields14.invoice_amount == 2250.0, fields14.invoice_amount)
check("T14: currency is still correctly USD", fields14.currency == "USD", fields14.currency)

hr("TEST 15: a real Interloop Purchase Order - a Sales Tax ID number\n"
   "('Sale Tax No. 04-04-6217-001-64') must not be misread as a date\n"
   "just because 'digits-digits-4digits' happens to look like one; the\n"
   "document's REAL date ('PO Date: 27-Jul-2026') must be found instead")
REAL_INTERLOOP_PO_TEXT = """Interloop Limited
PURCHASE ORDER - APPAREL
Sale Tax No. 04-04-6217-001-64
Office: National Tax No. 0688555-1
15-A, Peoples Colony No. 1
Faisalabad, Pakistan
Tel : 92-41-2619724
Supplier: Purchase Order:
YKK TAIWAN CO., LTD. PO No: 000000000071700
40, Sec. 2, Min-Chuan E. Road, Taipei, Taiwan PO Date: 27-Jul-2026
PO Approval Date: 30-Jul-2026
"""
fields15 = parse_supporting_document(REAL_INTERLOOP_PO_TEXT, [], "PO 71700.pdf", used_ocr=False, positional_pairs={})
check("T15: the Sales Tax ID's digit groups are NOT misread as a date (year 6217 is not a plausible invoice year)", fields15.invoice_date != "04-04-6217", fields15.invoice_date)
check("T15: the document's real date ('PO Date: 27-Jul-2026') is found instead", fields15.invoice_date == "27-Jul-2026", fields15.invoice_date)

hr("TEST 16: a real GRAND FORWARDING debit note with NO detected PDF table\n"
   "at all - the 'HAWB NO DESCRIPTION DEBIT CREDIT' header line is followed\n"
   "by ONE flattened data line with every column glued together\n"
   "('GFT-8173802 LHE 1CTN 13.0KGS USD 120.11') - the HAWB is the row's own\n"
   "first token, previously returned as Missing entirely since the old\n"
   "fallback required the WHOLE next line to be a clean, bare ID")
REAL_GRAND_HAWB_TEXT = (
    "TO :MOMENTUM LOGISTICS (PVT.) LIMITED\n"
    "INV DATE : 08/03/2026\n"
    "INV NO : GTAED26080027\n"
    "MAWB NO : 217-09685314\n"
    "LOT NO: GAE-26080020\n"
    "FLIGHT DATE : 08/02/2026\n"
    "HAWB NO DESCRIPTION DEBIT CREDIT\n"
    "GFT-8173802 LHE 1CTN 13.0KGS USD 120.11\n"
    "AIR FREIGHT USD 120.11\n"
    "** TOTAL CHARGE: USD 120.11\n"
)
fields16 = parse_supporting_document(REAL_GRAND_HAWB_TEXT, [], "DN SH.pdf", used_ocr=False, positional_pairs={})
check("T16: the HAWB is read as just 'GFT-8173802', not left Missing because the rest of the row is glued onto the same line", fields16.hawb_hbl == "GFT-8173802", fields16.hawb_hbl)

hr("TEST 17: a real SPEDICON invoice - the grand total is NEVER labelled\n"
   "'Total'/'Amount Due' at all, only spelled out in words on its own row\n"
   "('FORTY SIX THOUSAND NINE HUNDRED AND TWENTY SEVEN RUPEES ONLY'), with\n"
   "the numeral itself split by a stray PDF kerning space ('4 6,927'). The\n"
   "row directly under the 'AMOUNT RS.' header header is a MULTI-LINE cell\n"
   "of individual line-item amounts ('37,935\\n8,992'), not the total.")
REAL_SPEDICON_TABLE = [
    ["PARTICULARS", "AMOUNT RS."],
    ["EX.RATE\nALL IN AGREED $135 281\nEL FEE $32 281", "37,935\n8,992"],
    ["FORTY SIX THOUSAND NINE HUNDRED AND TWENTY SEVEN RUPEES ONLY", "4 6,927"],
]
fields17 = parse_supporting_document(
    "SPEDICON FREIGHT AND LOGISTICS\nPARTICULARS AMOUNT RS.\nALL IN AGREED $135 281 37,935\nEL FEE $32 281 8,992\nFORTY SIX THOUSAND NINE HUNDRED AND TWENTY SEVEN RUPEES ONLY 4 6,927\n",
    [REAL_SPEDICON_TABLE], "MOMENTUM LOGISTICS INVOICE SC508.pdf", used_ocr=False, positional_pairs={},
)
check("T17: invoice_amount is the real grand total (46,927), not the first line item (37,935) glued in the multi-line cell below the header", fields17.invoice_amount == 46927.0, fields17.invoice_amount)

hr("TEST 18: a vendor's own letterhead address ('Office # 320,3rd Floor\n"
   "Century Tower Kalma chowk ,Gulberg-II, Lahore.') must NOT be mistaken\n"
   "for Oracle's branch_location (the requesting Pakistani office) just\n"
   "because it's the first city name in the document - a structural false\n"
   "positive since a letterhead always comes before everything else")
REAL_SPEDICON_LETTERHEAD = (
    "SPEDICON FREIGHT AND LOGISTICS\n"
    "Office # 320,3rd Floor Century Tower Kalma chowk ,Gulberg-II, Lahore.\n"
    "Tel : 0300-4520126, Email : cus@spedicon-logistics.com\n"
    "INVOICE\n"
    "BL NO LLLKHI26715663KHI INVOICE # SC508\n"
    "Client MOMENTUM LOGISTICS PVT LTD Date 25-08-2026\n"
)
fields18 = parse_supporting_document(REAL_SPEDICON_LETTERHEAD, [], "MOMENTUM LOGISTICS INVOICE SC508.pdf", used_ocr=False, positional_pairs={})
check("T18: the vendor's own letterhead city is NOT reported as branch_location (honestly Missing, not a wrong guess)", fields18.branch_location is None, fields18.branch_location)

hr("TEST 19: a real SPEDICON negotiation thread - a SUPERSEDED early target\n"
   "ask ('All in Charges: 125 USD') must not be reported as this document's\n"
   "invoice_amount just because it's the first 'number CURRENCY' match in\n"
   "the flattened text - the vendor's actual later confirmation ('USD 135\n"
   "/ SHPT') is a different figure entirely, and Buying Rate verification\n"
   "already has its own dedicated logic for reading the real agreed rate\n"
   "from a thread like this one")
REAL_SPEDICON_THREAD = (
    "From: Imran Malik <imran@spedicon-logistics.com>\n"
    "Sent: Wednesday, July 8, 2026 4:38 PM\n"
    "To: Ammara Maqsood Ghillani\n"
    "Subject: RE: SC508//RE: EVA INJECTION MOLDING MACHINE SCREW | By Sea\n\n"
    "Please consider EXWRORK : USD 135 / SHPT.\n"
    "EL FEES: USD 35 / SHPT\n\n"
    "From: Ammara Maqsood Ghillani\n"
    "Sent: Wednesday, July 8, 2026 4:15 PM\n"
    "To: imran@spedicon-logistics.com\n"
    "Subject: RE: SC508//RE: EVA INJECTION MOLDING MACHINE SCREW | By Sea\n\n"
    "Kindly confirm if you can match below target:\n"
    "POL: SHENZHEN\n"
    "All in Charges: 125 USD\n\n"
    "From: Imran Malik <imran@spedicon-logistics.com>\n"
    "Sent: Wednesday, July 8, 2026 2:06 PM\n"
    "To: Ammara Maqsood Ghillani\n"
    "Subject: RE: SC508//RE: EVA INJECTION MOLDING MACHINE SCREW | By Sea\n\n"
    "Please see below charges based on 1 CBM & 246 KG\n"
    "POL: SHENZHEN\n"
    "All in Charges: 175 USD\n"
)
fields19 = parse_supporting_document(REAL_SPEDICON_THREAD, [], "RE_ SC508.msg", used_ocr=False, positional_pairs={})
check("T19: a correspondence thread's invoice_amount is left unset (not a superseded early figure) - Buying Rate verification handles the real rate separately", fields19.invoice_amount is None, fields19.invoice_amount)

hr("TEST 20: parse_numeric_amount - a PDF kerning artifact splitting ONE\n"
   "number's leading digit off with a stray space ('4 6,927') must merge\n"
   "back into 46,927 - but TWO genuinely separate comma-grouped amounts on\n"
   "one flattened line ('37,935 8,992', real line-item amounts squashed\n"
   "together) must NEVER be merged into one number")
check("T20: a stray-space-split leading digit is merged back ('4 6,927' -> 46927.0)", parse_numeric_amount("4 6,927") == 46927.0, parse_numeric_amount("4 6,927"))
check("T20: two separate multi-digit comma-grouped amounts are NOT merged ('37,935 8,992' stays 37935.0, the first one)", parse_numeric_amount("37,935 8,992") == 37935.0, parse_numeric_amount("37,935 8,992"))

hr("TEST 21: a real SPEDICON negotiation thread - the vendor's own email\n"
   "SIGNATURE block, repeated after every reply ('Cell: ...\\nE-Mail:\n"
   "...\\nOffice#320,...\\nGulberg lll\\nLahore Pakistan\\nwww...'), must not\n"
   "be mistaken for branch_location just because the city itself sits on\n"
   "a bare line with none of the address keywords - the address/contact\n"
   "lines immediately around it give the signature away instead")
REAL_SPEDICON_SIGNATURE_THREAD = (
    "Dear Ms\n\n"
    "Please see below charges based on 1 CBM & 246 KG\n\n"
    "POL: SHENZHEN\n\n"
    "All in Charges: 175 USD\n\n"
    "Best Regards,\n\n"
    "Imran Malik\n\n"
    "Spedicon Freight & Logistics\n"
    "Cell:  0300-4520126\n"
    "E-Mail:  imran@spedicon-logistics .com\n"
    "Office#320,Century Tower Kalma Chowk\n"
    "Gulberg lll\n"
    "Lahore Pakistan\n"
    "www.spedicon-logistics.com\n"
)
fields21 = parse_supporting_document(REAL_SPEDICON_SIGNATURE_THREAD, [], "RE_ SC508.msg", used_ocr=False, positional_pairs={})
check("T21: the vendor's own signature-block city is NOT reported as branch_location (honestly Missing, not a wrong guess)", fields21.branch_location is None, fields21.branch_location)

hr("TEST 22: a real MULTITRANS (Japanese forwarder) shipping advice - the\n"
   "invoice reference is only ever labelled '[INVOICE] REF.NO. ...', and\n"
   "OCR/extraction mangled the bracket to '[LINVOICE]] REF.NO. ...' - the\n"
   "real value (OEA26080011-F1) was previously left Missing entirely,\n"
   "falling back to an unrelated commodity invoice number from a totally\n"
   "different document instead")
REAL_MULTITRANS_TEXT = (
    "MULTITRANS, LTD.\n"
    "SHIPPING ADVICE & CHARGE INFORMATION\n"
    "TO MOMENTUM LOGISTICS (PRIVATE) LIMITED\n"
    "H.AWB: SSA-977455 NOTIFY:\n"
    "M.AWB: 217-0880 5775 CNTR NO:\n"
    "CHARGE INFORMATION EX-RATE: JPY 160.00 (USD)\n"
    "[LINVOICE]] REF.NO. OEA26080011-F1\n"
    "ITEM\n"
    "01 AIR FREIGHT JPY 43,765\n"
)
fields22 = parse_supporting_document(REAL_MULTITRANS_TEXT, [], "DN SH.pdf", used_ocr=False, positional_pairs={})
check("T22: the invoice reference is read from the garbled '[LINVOICE]] REF.NO.' label ('OEA26080011-F1'), not left Missing", fields22.invoice_number == "OEA26080011-F1", fields22.invoice_number)

hr("TEST 23: a real Oracle payment-request row - 'Request No.' (Oracle's\n"
   "own internal tracking number, distinct from the vendor's invoice\n"
   "number) sits BEFORE the Payment Type/Mode Of Payment anchor the row\n"
   "reconstruction anchors on, so nothing downstream of that anchor could\n"
   "ever see it - a new field, never captured anywhere before at all")
REAL_ORACLE_ROW_TEXT = "1 202608084 International Online GRAND FORWARDING LIMITED Lahore Lahore Office GTAED26080027 03-AUG-2026 30-AUG-2026 120.11 USD 278.15 217-09685314 GFT-8173802 AIJ-153/27"
fields23 = parse_oracle_document_from_text(REAL_ORACLE_ROW_TEXT)
check("T23: the request number (202608084) is read from before the Payment Type/Mode Of Payment anchor, not left Missing", fields23.request_number == "202608084", fields23.request_number)
check("T23: the SR No ('1') immediately before it is NOT mistaken for the request number itself", fields23.request_number != "1", fields23.request_number)
check("T23: the rest of the row still resolves correctly alongside it (vendor, invoice number)", fields23.vendor_name == "GRAND FORWARDING LIMITED" and fields23.invoice_number == "GTAED26080027", (fields23.vendor_name, fields23.invoice_number))

print(f"\n\n=== VENDOR TEST RESULTS: {len(PASS)} passed, {len(FAIL)} failed ===")
if FAIL:
    print("FAILED:", FAIL)
    sys.exit(1)
