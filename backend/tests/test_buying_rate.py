"""Buying Rate verification suite: reconciles the FINAL agreed freight
rate from a real negotiation email thread against a debit note's own
charges table. Uses REAL content from an actual case (a rate agreed
across two separate points in a long correspondence - the base freight
quoted once, an extra "Profit Share" confirmed only in the final reply -
compared against the real S02268638 debit note). Requires the backend
running at http://127.0.0.1:8000.
"""
import os
import sys
from email.message import EmailMessage

import fitz
import requests

BASE = "http://127.0.0.1:8000"
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(TESTS_DIR, "fixtures")

sys.path.insert(0, os.path.dirname(TESTS_DIR))
from app.services.buying_rate import (  # noqa: E402
    verify_buying_rate,
    is_correspondence_thread,
    extract_agreed_rate_components,
    extract_charged_components,
    _split_messages,
    _charged_total_confirmed_in_thread,
)
from app.schemas.payment import ExtractedFields  # noqa: E402
from app.services.email_parser import _strip_invisible_obfuscation_chars, _repair_mojibake  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name, "" if cond else f"-> {detail}")


def hr(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


# The REAL negotiation thread text (from an actual case): freight quoted
# once early on ("Freight & Ex work : USD 290.00 all in"), reconfirmed
# valid weeks later with no number restated, then a SEPARATE "Profit
# Share" charge confirmed only in the final, most recent reply
# ("Please consider USD: 10/- for this shipment.") in response to
# "Please advise PS" - never mentioned anywhere in the original quote.
REAL_THREAD = """Dear Omer,

Please find the attached DN



From: Roheel Omer <roheel.omer@momentum.com.pk>
Sent: Thursday, August 20, 2026 11:41 AM
To: Monika Loganathan <monika.loganathan@asyad.com>; Manoj Kumar <manoj.kumar@asyad.com>
Cc: Kamran Khan <kamran.k@momentum.com.pk>
Subject: RE: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21951MLHE/TMORG#A8741 // 176-64239114

Dear Monika,

Please consider USD: 10/- for this shipment.

Kind Regards,

\tRoheel Omer
\tManager Operations - Air
\tM: +92 323 4811397
\tE:   roheel.omer@momentum.com.pk



From: Monika Loganathan <monika.loganathan@asyad.com>
Sent: Thursday, August 20, 2026 11:04 AM
To: Roheel Omer <roheel.omer@momentum.com.pk>; Manoj Kumar <manoj.kumar@asyad.com>
Cc: Kamran Khan <kamran.k@momentum.com.pk>
Subject: RE: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21951MLHE/TMORG#A8741 // 176-64239114

Dear Omer,

Please advise PS

Monika Loganathan
Operation Executive (Air Export)
SFS


From: Junaid Khalid <Junaid.khalid@momentum.com.pk>
Sent: Thursday, August 13, 2026 11:43 AM
To: Jaison Dsouza <jaison.dsouza@asyad.com>; Abaid Alam <abaid@momentum.com.pk>
Subject: RE: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21837MLHE

Dear Jaison,

Please proceed the shipment to ISB.

Junaid Khalid
\tDeputy Manager Pricing & Customer Service
\tM: +92 324 4252454
\tE:  Junaid.khalid@momentum.com.pk

From: Jaison Dsouza <jaison.dsouza@asyad.com>
Sent: Thursday, 13 August 2026 12:27 pm
To: Junaid Khalid <Junaid.khalid@momentum.com.pk>; Abaid Alam <abaid@momentum.com.pk>
Subject: Re: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21837MLHE

HI Junaid

Rates valid

Regards

\t\t\tJaison Dsouza
Commercial Manager
SFS

From: Junaid Khalid <Junaid.khalid@momentum.com.pk>
Sent: Thursday, August 13, 2026 11:07 AM
To: Jaison Dsouza <jaison.dsouza@asyad.com>; Abaid Alam <abaid@momentum.com.pk>
Subject: RE: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21837MLHE

Dear Jaison,

Please urgently confirm if the below rates are valid?

Junaid Khalid
\tDeputy Manager Pricing & Customer Service
\tM: +92 324 4252454
\tE:  Junaid.khalid@momentum.com.pk

From: Jaison Dsouza <jaison.dsouza@asyad.com>
Sent: Wednesday, 29 July 2026 5:48 pm
To: Junaid Khalid <Junaid.khalid@momentum.com.pk>; Abaid Alam <abaid@momentum.com.pk>
Subject: Re: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21837MLHE

Hi Junaid

Yes proceed

Regards

\t\t\tJaison Dsouza
Commercial Manager
SFS

From: Jaison Dsouza <jaison.dsouza@asyad.com>
Sent: Wednesday, July 29, 2026 2:25 PM
To: Abaid Alam <abaid@momentum.com.pk>
Subject: Re: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21837MLHE

Hi Abaid

Please find below offer

AOL: DXB
AOA : ISB

Airline : EK
Freight & Ex work : USD 290.00 all in

Rates quoted for GCR
Offered net rates

Regards

\t\t\tJaison Dsouza
Commercial Manager
SFS

From: Abaid Alam <abaid@momentum.com.pk>
Sent: Wednesday, July 29, 2026 12:37 PM
To: Jaison Dsouza <jaison.dsouza@asyad.com>; Anand Noronha <anand.noronha@asyad.com>
Subject: Request for Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis - Universal Indicators and Power Supply - NMCS SO # || 21837MLHE

Hi,

POD: ISB

Please quote Ex-Works and Air Freight Charges from Dubai to Islamabad Airport Pakistan on Ex-Works basis.

The shipment details are given as under:

          1. Product Description: Universal Indicators and Power Supply
          2. Cargo Type: General Shipment
          3. Total No. of Boxes:  01 Box
          4. Total Estimated Gross Weight and dimensions of 01 Box: 6.71 KG @ 37x 34x29 CM

Waiting your swift response.

Abaid Alam
\tPricing Executive & Customer Service
\tM: +92 306 1034391
\tE: abaid@momentum.com.pk
"""

# The REAL S02268638 debit note's own charges table.
REAL_DN_TEXT = """TAX INVOICE S02268638 Page 1 of 1
MOMENTUM LOGISTICS
INVOICE DATE: 23-Aug-26
SHIPMENT: S02268638
DUE DATE: 23-Aug-26
CHARGES
DESCRIPTION VAT IN USD CHARGES IN USD
Freight & Ex work Zero Rated 290.00
Profit Share Zero Rated 10.00
Please contact us within 7 days should there be any discrepancies. SUBTOTAL 300.00
ADD VAT 0.00
TOTAL USD 300.00
VAT in AED 0.00
Amt Due USD 300.00 Invoiced USD 300.00
"""

hr("TEST 1: unit-level extraction against the REAL thread and REAL DN text")
thread_doc = ExtractedFields(source_document="BUYING.msg", raw_text=REAL_THREAD)
dn_doc = ExtractedFields(source_document="S02268638 DN.pdf", raw_text=REAL_DN_TEXT)
result = verify_buying_rate([thread_doc, dn_doc])
check("T1: status MATCHED", result.status == "MATCHED", result)
check("T1: agreed total is 300.00 (290 quoted + 10 confirmed later)", result.agreed_total == 300.0, result.agreed_total)
check("T1: charged total is 300.00 (from the real DN)", result.charged_total == 300.0, result.charged_total)
check("T1: difference is 0", result.difference == 0.0, result.difference)
check("T1: the base freight rate was found", any(c.amount == 290.0 for c in result.agreed_components), result.agreed_components)
check("T1: the LATER, separately-confirmed charge was found too", any(c.amount == 10.0 for c in result.agreed_components), result.agreed_components)

hr("TEST 2: MISMATCH when the DN charges something different from what was agreed")
dn_mismatch = ExtractedFields(source_document="DN.pdf", raw_text="CHARGES\nDESCRIPTION VAT IN USD CHARGES IN USD\nFreight & Ex work Zero Rated 290.00\nProfit Share Zero Rated 60.00\nTOTAL USD 350.00\n")
result2 = verify_buying_rate([thread_doc, dn_mismatch])
check("T2: status MISMATCH", result2.status == "MISMATCH", result2)
check("T2: difference is 50.00", result2.difference == 50.0, result2.difference)

hr("TEST 3: UNABLE_TO_VERIFY when no supporting document's charges can be read")
result3 = verify_buying_rate([thread_doc])
check("T3: status UNABLE_TO_VERIFY", result3.status == "UNABLE_TO_VERIFY", result3)
check("T3: the agreed rate was still identified", result3.agreed_total == 300.0, result3.agreed_total)

hr("TEST 4: UNABLE_TO_VERIFY when the thread has no rate at all")
no_rate_thread = (
    "From: A <a@x.com>\nSent: Monday, 1 Jan 2026 10:00 AM\nTo: B <b@x.com>\nSubject: RE: Shipment status\n\n"
    "Please proceed with collection.\n\n"
    "From: B <b@x.com>\nSent: Sunday, 31 Dec 2025 9:00 AM\nTo: A <a@x.com>\nSubject: Shipment status\n\n"
    "Booking initiated.\n"
)
thread_no_rate = ExtractedFields(source_document="thread.msg", raw_text=no_rate_thread)
result4 = verify_buying_rate([thread_no_rate, dn_doc])
check("T4: status UNABLE_TO_VERIFY", result4.status == "UNABLE_TO_VERIFY", result4)

hr("TEST 5: no section at all when there's no correspondence thread among supporting docs")
result5 = verify_buying_rate([dn_doc])
check("T5: returns None (feature only activates when a thread is present)", result5 is None, result5)

hr("TEST 6: end-to-end through the real running API - PDF + genuine .eml uploaded together")
dn_lines = [
    "SKYBRIDGE FREIGHT SOLUTIONS LLC (DUBAI)", "TAX INVOICE S02268638", "MOMENTUM LOGISTICS",
    "INVOICE DATE: 23-Aug-26", "SHIPMENT: S02268638", "DUE DATE: 23-Aug-26",
    "CHARGES", "DESCRIPTION VAT IN USD CHARGES IN USD",
    "Freight & Ex work Zero Rated 290.00", "Profit Share Zero Rated 10.00",
    "SUBTOTAL 300.00", "ADD VAT 0.00", "TOTAL USD 300.00",
]
doc = fitz.open()
page = doc.new_page(width=595, height=842)
y = 40
for line in dn_lines:
    page.insert_text((40, y), line, fontsize=9)
    y += 16
dn_path = f"{FIX}/buying_rate_dn.pdf"
doc.save(dn_path)
doc.close()

msg = EmailMessage()
msg["From"] = "Roheel Omer <roheel.omer@momentum.com.pk>"
msg["To"] = "Monika Loganathan <monika.loganathan@asyad.com>"
msg["Subject"] = "RE: Request for Ex-Works and Air Freight Charges - NMCS SO # || 21951MLHE"
msg.set_content(REAL_THREAD)
eml_path = f"{FIX}/buying_rate_thread.eml"
with open(eml_path, "wb") as f:
    f.write(bytes(msg))

c = requests.post(f"{BASE}/cases", json={"notes": "buying rate test"}).json()["id"]
oracle_text = "Payment Type: International\nMode Of Payment: Online\nVendor Name: SKYBRIDGE FREIGHT SOLUTIONS LLC\nInvoice No: S02268638\nInvoice Date: 23-AUG-2026\nAmount: 300.00\nCurrency: USD\n"
r = requests.post(f"{BASE}/cases/{c}/oracle-text", json={"text": oracle_text})
check("T6: oracle text accepted", r.status_code == 200, r.text)

with open(dn_path, "rb") as f1, open(eml_path, "rb") as f2:
    files = [("files", ("S02268638 DN.pdf", f1, "application/pdf")), ("files", ("BUYING.eml", f2, "message/rfc822"))]
    r = requests.post(f"{BASE}/cases/{c}/supporting-documents", files=files)
check("T6: PDF + .eml correspondence uploaded together (endpoint accepts .eml now)", r.status_code == 200, r.text)

r = requests.post(f"{BASE}/cases/{c}/verify")
check("T6: verify ran", r.status_code == 200, r.text)
vr = r.json()["verification_results"]
brv = vr.get("buying_rate_verification")
check("T6: buying_rate_verification section present in the API response", brv is not None, vr)
if brv:
    check("T6: status MATCHED end-to-end", brv["status"] == "MATCHED", brv)
    check("T6: charged_source_document is the DN", brv["charged_source_document"] == "S02268638 DN.pdf", brv)

hr("TEST 7: the DN is ATTACHED INSIDE the correspondence itself (a real pattern -\n"
   "the final reply literally says \"Please find the attached DN\") - only ONE\n"
   "file (the .eml) is uploaded, no separate DN upload at all")
msg2 = EmailMessage()
msg2["From"] = "Roheel Omer <roheel.omer@momentum.com.pk>"
msg2["To"] = "Monika Loganathan <monika.loganathan@asyad.com>"
msg2["Subject"] = "RE: Request for Ex-Works and Air Freight Charges - NMCS SO # || 21951MLHE"
msg2.set_content(REAL_THREAD)
with open(dn_path, "rb") as f:
    dn_bytes = f.read()
msg2.add_attachment(dn_bytes, maintype="application", subtype="pdf", filename="S02268638 DN.pdf")
eml_with_dn_path = f"{FIX}/buying_rate_thread_with_dn.eml"
with open(eml_with_dn_path, "wb") as f:
    f.write(bytes(msg2))

c2 = requests.post(f"{BASE}/cases", json={"notes": "buying rate nested-pdf test"}).json()["id"]
r = requests.post(f"{BASE}/cases/{c2}/oracle-text", json={"text": oracle_text})
check("T7: oracle text accepted", r.status_code == 200, r.text)

with open(eml_with_dn_path, "rb") as f:
    r = requests.post(f"{BASE}/cases/{c2}/supporting-documents", files={"files": ("BUYING.eml", f, "message/rfc822")})
check("T7: uploading ONLY the .eml is accepted", r.status_code == 200, r.text)
doc_names = [d["file_name"] for d in r.json()["documents"]]
check("T7: the DN embedded inside the .eml became its OWN supporting document", "S02268638 DN.pdf" in doc_names, doc_names)
check("T7: the correspondence itself is ALSO a supporting document", "BUYING.eml" in doc_names, doc_names)

r = requests.post(f"{BASE}/cases/{c2}/verify")
check("T7: verify ran", r.status_code == 200, r.text)
vr2 = r.json()["verification_results"]
brv2 = vr2.get("buying_rate_verification")
check("T7: buying_rate_verification status MATCHED from the embedded DN alone", brv2 is not None and brv2["status"] == "MATCHED", brv2)
inv_num_item = next((i for i in vr2["items"] if i["field"] == "Invoice Number"), None)
inv_amt_item = next((i for i in vr2["items"] if i["field"] == "Invoice Amount"), None)
check("T7: Invoice Number MATCHED (read from the embedded DN)", inv_num_item and inv_num_item["status"] == "MATCHED", inv_num_item)
check("T7: Invoice Amount MATCHED (read from the embedded DN)", inv_amt_item and inv_amt_item["status"] == "MATCHED", inv_amt_item)

hr("TEST 8: a real thread mixing \"Sent:\" (Outlook legs) and \"Date:\" (non-Outlook\n"
   "legs) in the SAME conversation, a charge REVISED mid-thread, a per-unit rate\n"
   "that must be excluded from the total (not silently mis-summed), and an\n"
   "invoice whose own layout spells out rate x weight = line total per charge")
REAL_THREAD_MIXED_HEADERS = """Dear all
Enclosed debit note for your ref.
Total：$10961.88

From: Roheel Omer <mailto:roheel.omer@momentum.com.pk>
Date: 2026-08-18 16:51
To: Aria@xpalogistics.com <mailto:Aria@xpalogistics.com> ; Junaid Khalid <mailto:Junaid.khalid@momentum.com.pk>
CC: ken <mailto:ken@xpalogistics.com>
Subject: RE: Re: Additional AF of RPC Tex 24 (Adidas) PO 1028008 // 11851MKHI-V20260830 // XPA2608270 // 176-60920672

Dear Aria,

Please consider PS USD: 10/- and Original HAWB Charges USD: 15/- approved also.

Kind Regards,
Roheel Omer

From: Aria@xpalogistics.com <Aria@xpalogistics.com>
Sent: Tuesday, August 18, 2026 1:45 PM
To: Roheel Omer <roheel.omer@momentum.com.pk>; Junaid Khalid <Junaid.khalid@momentum.com.pk>
Subject: Re: Re: Additional AF of RPC Tex 24 (Adidas) PO 1028008 // 11851MKHI-V20260830 // XPA2608270 // 176-60920672

Dear All,

pls kindly advise us the P/S for this shipment and DN will provide you once available, tks!

MAWB# 176-60920672
HAWB# XPA2608270

From: vivi@xpalogistics.com <mailto:vivi@xpalogistics.com>
Date: 2026-08-14 14:16
To: Roheel Omer <mailto:roheel.omer@momentum.com.pk> ; Aria <mailto:Aria@xpalogistics.com>
Subject: Re: Additional AF of RPC Tex 24 (Adidas) PO 1028008 // 11851MKHI

dear Roheel

for 3271kg, local usd420, pls confirm

From: Roheel Omer <mailto:roheel.omer@momentum.com.pk>
Date: 2026-08-14 12:31
To: VIVI <mailto:vivi@xpalogistics.com> ; Aria@xpalogistics.com <mailto:Aria@xpalogistics.com>
Subject: Additional AF of RPC Tex 24 (Adidas) PO 1028008 // 11851MKHI

Dear Vivi,

Please contact below supplier and move shipment on EK 18th Flight.

Agreed rates
A/F: USD: 3.23/Kg and Local USD: 390/-

Cargo details
3008KGS / 32 = 94 cartons
"""

REAL_INVOICE_RATE_BREAKDOWN = """SHENZHEN XPA INTERNATIONAL LOGISTICS. CO.,LTD
INVOICE
TO: MOMENTUM LOGISTICS (PRIVATE) LIMITED INVOICE NO. : AINV2608270
JOB NO. : XPAAJ2608270
DATE : 19-Aug-2026
MAWB NO. : 176-60920672
HAWB NO. : XPA2608270
PCS/CTNS : 94 G.W.: 3256 KGS / DIM: 12.26 CBM
AIR FREIGHT : USD 3.23 / KG X 3256.00 EX RATE 1.00 USD 10516.88
LOCAL FEE : USD 420 / SHPT X 1.00 EX RATE 1.00 USD 420.00
ORIGINAL HAWB : USD 15 / SHPT X 1.00 EX RATE 1.00 USD 15.00
PROFIT SHARE : USD 10 / SHPT X 1.00 EX RATE 1.00 USD 10.00
TOTAL AMOUNT: USD 10961.88
"""

thread_mixed_doc = ExtractedFields(source_document="XPA_thread.msg", raw_text=REAL_THREAD_MIXED_HEADERS)
invoice_doc = ExtractedFields(source_document="AINV2608270.pdf", raw_text=REAL_INVOICE_RATE_BREAKDOWN)

check("T8: correspondence thread IS detected despite mixed Sent:/Date: headers", is_correspondence_thread(REAL_THREAD_MIXED_HEADERS))
agreed = extract_agreed_rate_components(REAL_THREAD_MIXED_HEADERS)
agreed_by_label = {c.label.lower(): c for c in agreed}
check("T8: 'PS' (abbreviated Profit Share) found", "ps" in agreed_by_label and agreed_by_label["ps"].amount == 10.0, agreed)
check("T8: 'Original HAWB Charges' found", any("hawb" in k for k in agreed_by_label) and next(c for k, c in agreed_by_label.items() if "hawb" in k).amount == 15.0, agreed)
check("T8: 'Local' found at its REVISED value (420, not the original 390)", "local" in agreed_by_label and agreed_by_label["local"].amount == 420.0, agreed)
check("T8: the per-Kg 'A/F' rate is flagged per_unit (not a flat charge)", "a/f" in agreed_by_label and agreed_by_label["a/f"].per_unit is True, agreed)

charged, charged_total, charged_ccy = extract_charged_components(REAL_INVOICE_RATE_BREAKDOWN)
check("T8: invoice's rate-breakdown lines read as their LINE TOTAL, not the per-unit rate", any(c.amount == 10516.88 for c in charged), charged)
check("T8: invoice grand total read correctly despite 'TOTAL AMOUNT:' wording", charged_total == 10961.88 and charged_ccy == "USD", (charged_total, charged_ccy))

result = verify_buying_rate([thread_mixed_doc, invoice_doc])
check("T8: the per-Kg 'A/F' rate matches the invoice's OWN per-Kg rate for Air Freight", any(c.label == "Air Freight (Rate)" and c.amount == 3.23 for c in result.charged_components), result.charged_components)
check("T8: the rate was cross-confirmed and its computed line total (3.23 x 3256 = 10516.88) included in the agreed total", result.agreed_total == 10961.88, result.agreed_total)
check("T8: status is MATCHED - the rate x weight calculation reconciles exactly with the invoice", result.status == "MATCHED", result)
check("T8: the details explain the rate was confirmed and computed, not just silently summed", "rate confirmed" in result.details and "3.23" in result.details, result.details)

hr("TEST 9: a RATE MISMATCH is caught explicitly - the invoice charges a\n"
   "DIFFERENT per-Kg rate than what was actually agreed (someone overcharged)")
invoice_wrong_rate = REAL_INVOICE_RATE_BREAKDOWN.replace("USD 3.23 / KG X 3256.00 EX RATE 1.00 USD 10516.88", "USD 3.50 / KG X 3256.00 EX RATE 1.00 USD 11396.00")
invoice_wrong_rate_doc = ExtractedFields(source_document="AINV2608270.pdf", raw_text=invoice_wrong_rate)
result9 = verify_buying_rate([thread_mixed_doc, invoice_wrong_rate_doc])
check("T9: status is NOT a false MATCH when the charged rate differs from the agreed rate", result9.status != "MATCHED", result9)
check("T9: the RATE MISMATCH is called out explicitly in the details", "RATE MISMATCH" in result9.details, result9.details)
check("T9: the wrong rate's amount is NOT silently included in the agreed total", result9.agreed_total == 445.0, result9.agreed_total)

hr("TEST 10: no rate breakdown on the charged side at all (a simple flat invoice) -\n"
   "falls back to computing agreed_rate x the weight stated on that same document")
simple_invoice = """INVOICE
TO: MOMENTUM LOGISTICS (PRIVATE) LIMITED INVOICE NO. : AINV2608270
PCS/CTNS : 94 G.W.: 3256 KGS / DIM: 12.26 CBM
AIR FREIGHT 10516.88
TOTAL AMOUNT: USD 10961.88
"""
simple_invoice_doc = ExtractedFields(source_document="AINV2608270_simple.pdf", raw_text=simple_invoice)
result10 = verify_buying_rate([thread_mixed_doc, simple_invoice_doc])
check("T10: the agreed rate (3.23/Kg) was multiplied by the invoice's own stated weight (3256 Kg)", result10.agreed_total == 445.0 + round(3.23 * 3256, 2), result10.agreed_total)
check("T10: the details clearly mark this as a COMPUTED figure, not a directly-stated one", "computed" in result10.details.lower(), result10.details)

hr("TEST 11: a real German freight-forwarder thread - a VAT ID glued to an\n"
   "unrelated 'Local Court' phrase must NOT be read as a 'Local' charge, a\n"
   "currency spelled as a WORD ('Euro:20/-') must still be recognized, and a\n"
   "third real invoice layout ('AF Air Freight 453.25 EUR NT') must be readable")
REAL_GERMAN_THREAD = """From: Yusuf Keles
Sent: 14 Aug 2026 09:00
To: Zahid Mehmood
Subject: RE: Request for Perifil PA/S 60 Trial Samples [ML-11787MKHI-A3]

Dear Yusuf,

Please proceed and share CIPL also.

Your profit share is Euro:20/- for this shipment.

Kind Regards,

Quick Cargo Service GmbH, registered office: Cargo City Sued, 60549 Frankfurt, Germany. Managing Directors: Stephan Haltmayer, Dr. Jennifer Melnyk. * Commercial Register: HRB 14554 * Frankfurt am Main Local Court * VAT ID No.: DE114202533 *

From: Zahid Mehmood
Sent: 13 Aug 2026 15:00
To: Yusuf Keles
Subject: RE: Request for Perifil PA/S 60 Trial Samples [ML-11787MKHI-A3]

Pls also advise your profit share for the D/N.

Thanks in Advance!

Quick Cargo Service GmbH, registered office: Cargo City Sued, 60549 Frankfurt, Germany. Managing Directors: Stephan Haltmayer, Dr. Jennifer Melnyk. * Commercial Register: HRB 14554 * Frankfurt am Main Local Court * VAT ID No.: DE114202533 *
"""
german_thread_doc = ExtractedFields(source_document="AW_thread.msg", raw_text=REAL_GERMAN_THREAD)

check("T11: correspondence thread IS detected", is_correspondence_thread(REAL_GERMAN_THREAD))
agreed11 = extract_agreed_rate_components(REAL_GERMAN_THREAD)
check("T11: NO bogus 'Local' component from the VAT ID glued to 'Local Court'", not any(c.label.lower() == "local" for c in agreed11), agreed11)
check("T11: exactly one real component found (Profit Share)", len(agreed11) == 1, agreed11)
check("T11: 'Profit Share' correctly read as EUR (word-form 'Euro:20/-'), not the USD default", agreed11 and agreed11[0].currency == "EUR" and agreed11[0].amount == 20.0, agreed11)

REAL_GERMAN_INVOICE = """Invoice 490212610654
EXW Exworks charges 159.40 EUR NT
AF Air Freight 453.25 EUR NT
2.59 EUR/kg x 175 kg
PS Profit Share 20.00 EUR NT
Taxfree (NT) 632.65 EUR
Total amount 632.65 EUR
"""
german_invoice_doc = ExtractedFields(source_document="invoice_490212610654.pdf", raw_text=REAL_GERMAN_INVOICE)
charged11, charged_total11, charged_ccy11 = extract_charged_components(REAL_GERMAN_INVOICE)
charged11_by_label = {c.label.lower(): c for c in charged11}
check("T11: 'AF Air Freight 453.25 EUR NT' line read correctly", "air freight" in charged11_by_label and charged11_by_label["air freight"].amount == 453.25 and charged11_by_label["air freight"].currency == "EUR", charged11)
check("T11: 'PS Profit Share 20.00 EUR NT' line read correctly", "profit share" in charged11_by_label and charged11_by_label["profit share"].amount == 20.0, charged11)
check("T11: 'Total amount 632.65 EUR' (amount BEFORE currency) grand total read correctly", charged_total11 == 632.65 and charged_ccy11 == "EUR", (charged_total11, charged_ccy11))

result11 = verify_buying_rate([german_thread_doc, german_invoice_doc])
check("T11: end-to-end verification runs with a real, sane comparison (not an 'Unable to Verify' with a $114 million bogus charge)", result11.agreed_total == 20.0 and result11.charged_total == 632.65, result11)

hr("TEST 12: a real Bangladesh->Pakistan air-freight case - a HAIR SPACE\n"
   "(an anti-scraping character some corporate signatures inject) breaking a\n"
   "decimal rate apart, a FOURTH real invoice layout ('International Freight\n"
   "- 122 KG @ USD 1.45/KG Exempt 176.90'), and picking the itemized copy\n"
   "of a duplicate-uploaded invoice over a bare-total copy of the same doc")
HAIR_SPACE = chr(0x200A)
REAL_BD_THREAD = f"""From: Roheel Omer
Sent: 27 Jul 2026 10:00
To: Md. Mohiddun Khan
Subject: RE: DRAFT HAWB & DOCS || SAB Sts---27/7 || 21844MLHE

Dear Mohiddun, Please proceed. Please mention tact rate on MAWB USD:{HAIR_SPACE}1.{HAIR_SPACE}50/KG. Kind Regards, Roheel Omer Manager Operations - Air M: +92 323 4811397 E: roheel.{HAIR_SPACE}omer@{HAIR_SPACE}momentum.{HAIR_SPACE}com.{HAIR_SPACE}pk

From: Md. Mohiddun Khan
Sent: 26 Jul 2026 15:00
To: Roheel Omer
Subject: RE: DRAFT HAWB & DOCS || SAB Sts---27/7 || 21844MLHE

Please share the rate for this shipment.
"""
check("T12: the HAIR SPACE is stripped and the decimal number reconstructed correctly", _strip_invisible_obfuscation_chars(f"1.{HAIR_SPACE}50") == "1.50")

# email_parser._decoded_text() strips these characters at ingestion time
# (verified separately, end-to-end, against the real .msg file) - so by
# the time buying_rate.py ever sees the text, in production, it has
# already been through that pass. Applying it here mirrors that pipeline
# instead of duplicating the stripping responsibility inside buying_rate.py.
REAL_BD_THREAD = _strip_invisible_obfuscation_chars(REAL_BD_THREAD)
bd_thread_doc = ExtractedFields(source_document="Buying.msg", raw_text=REAL_BD_THREAD)
check("T12: correspondence thread IS detected", is_correspondence_thread(REAL_BD_THREAD))
agreed12 = extract_agreed_rate_components(REAL_BD_THREAD)
check("T12: the rate reads as USD 1.50/Kg (not USD 1.00, the digits after the hair space are not lost)", agreed12 and agreed12[0].amount == 1.5 and agreed12[0].currency == "USD", agreed12)
check("T12: the rate is correctly flagged per_unit/kg (the '/KG' suffix wasn't severed from the number)", agreed12 and agreed12[0].per_unit is True and agreed12[0].unit == "kg", agreed12)

REAL_BD_INVOICE_BARE = """INVOICE 00030866
CHARGES
DESCRIPTION VAT IN USD CHARGES IN USD
International Freight 286.90
TOTAL USD 286.90
"""
REAL_BD_INVOICE_ITEMIZED = """INVOICE 00030866
CHARGES
DESCRIPTION VAT IN USD CHARGES IN USD
EXW CHARGES Exempt 100.00
Profit Share Exempt 10.00
International Freight - 122 KG @ USD 1.45/KG Exempt 176.90
TOTAL USD 286.90
"""
charged12, charged_total12, charged_ccy12 = extract_charged_components(REAL_BD_INVOICE_ITEMIZED)
charged12_by_label = {c.label.lower(): c for c in charged12}
check("T12: 'International Freight - 122 KG @ USD 1.45/KG Exempt 176.90' read as its own line (previously silently dropped: too long for the older pattern's 45-char label cap)", "international freight" in charged12_by_label and charged12_by_label["international freight"].amount == 176.9, charged12)
check("T12: the embedded per-Kg rate (1.45) is ALSO captured as its own per_unit component", any(c.label == "International Freight (Rate)" and c.amount == 1.45 and c.per_unit and c.qty == 122.0 for c in charged12), charged12)
check("T12: grand total still reads correctly (286.90)", charged_total12 == 286.9 and charged_ccy12 == "USD", (charged_total12, charged_ccy12))

bare_doc = ExtractedFields(source_document="DN..pdf", raw_text=REAL_BD_INVOICE_BARE)
itemized_doc = ExtractedFields(source_document="DN..pdf", raw_text=REAL_BD_INVOICE_ITEMIZED)
result12a = verify_buying_rate([bd_thread_doc, bare_doc, itemized_doc])
check("T12: given a duplicate upload (bare copy FIRST, itemized copy SECOND), the itemized copy's real charges are used, not the bare copy's empty list", len(result12a.charged_components) > 0, result12a.charged_components)
result12b = verify_buying_rate([bd_thread_doc, itemized_doc, bare_doc])
check("T12: order doesn't matter - itemized copy wins even when it comes FIRST", len(result12b.charged_components) > 0, result12b.charged_components)

check("T12: a genuine RATE MISMATCH is caught (agreed USD 1.50/Kg vs charged USD 1.45/Kg) - not silently ignored or falsely matched", "RATE MISMATCH" in result12a.details and result12a.status != "MATCHED", result12a)

hr("TEST 13: code-review findings - SUB TOTAL misread as the grand total,\n"
   "a trailing (not leading) currency code being discarded, and no\n"
   "financially-meaningless cross-currency 'difference' figure")
from app.services.buying_rate import _GRAND_TOTAL_RE  # noqa: E402

m13 = _GRAND_TOTAL_RE.search("SUB TOTAL JPY 38,965 some remarks GRAND TOTAL JPY 43,765")
check("T13: 'SUB TOTAL' (with a space) is NOT misread as the grand total - the real 'GRAND TOTAL' line further down is", m13 and m13.group(0).endswith("43,765"), m13)

agreed13 = extract_agreed_rate_components("Profit Share: 20 EUR is fine.")
check("T13: a TRAILING currency code ('20 EUR', amount before the code) is read as EUR, not defaulted to USD", agreed13 and agreed13[0].currency == "EUR" and agreed13[0].amount == 20.0, agreed13)

cross_currency_thread = """From: A
Sent: 1 Jan 2026
To: B
Subject: Rate

Profit Share: 20 EUR confirmed.

From: B
Sent: 31 Dec 2025
To: A
Subject: Rate

Please confirm rate.
"""
result13 = verify_buying_rate([
    ExtractedFields(source_document="t.msg", raw_text=cross_currency_thread),
    ExtractedFields(source_document="inv.pdf", raw_text="TOTAL USD 300.00"),
])
check("T13: a cross-currency comparison (agreed EUR vs charged USD) never reports a meaningless numeric 'difference'", result13.difference is None, result13.difference)
check("T13: ...but still correctly flags the currency mismatch in status/details", result13.status == "MISMATCH" and "Currency mismatch" in result13.details, result13)

hr("TEST 14: a real 45-message thread - an unrelated OLDER quote for a\n"
   "COMPLETELY DIFFERENT shipment ('Agreed charges are Euro 2351', a\n"
   "different subject line, 42 messages back) must not be ADDED to the\n"
   "current, final confirmation ('Buying EUR 3103.20/ALL IN') just because\n"
   "neither one has a recognized charge-type label")
REAL_MERGED_THREAD = """From: Kamran Khan
Sent: 29 Aug 2026 09:00
To: Tanja
Subject: RE: invoice_239543 // OEHAM260702488

Dear Kamran Sb ,

We are proceed buying as per below agreed rate.

Buying EUR 3103.20/ALL IN

From: Tanja
Sent: 28 Aug 2026 15:00
To: Kamran Khan
Subject: RE: invoice_239543 // OEHAM260702488

Please confirm the final rate for this shipment.

From: Kamran Khan
Sent: 1 Jun 2026 10:00
To: Tanja
Subject: RE: LPSEA8491/2025 /Q0003664 update // IMPORT USED MACHINERY | GEAR HOBING MACHINE | LIEBHERR.LC122 | LOADED INTO CONTAINER | 1x 20 OPEN TOP | SWH GmbH // 21418MLHE

Dear Tanja,

Agreed charges are Euro 2351. Please maintain same and proceed further.

Kind Regards,
Kamran Khan

From: Tanja
Sent: 30 May 2026 09:00
To: Kamran Khan
Subject: RE: LPSEA8491/2025 /Q0003664 update // IMPORT USED MACHINERY | GEAR HOBING MACHINE | LIEBHERR.LC122 | LOADED INTO CONTAINER | 1x 20 OPEN TOP | SWH GmbH // 21418MLHE

Please advise charges for this one too.
"""
agreed14 = extract_agreed_rate_components(REAL_MERGED_THREAD)
check("T14: only ONE component is extracted from the whole thread, not one per unlabeled mention", len(agreed14) == 1, agreed14)
check("T14: the CURRENT, final confirmation (EUR 3103.20) is the one kept", agreed14 and agreed14[0].amount == 3103.2 and agreed14[0].currency == "EUR", agreed14)
check("T14: the unrelated older quote for a DIFFERENT shipment (EUR 2351) is NOT added on top of it", sum(c.amount for c in agreed14) == 3103.2, agreed14)

merged_thread_doc = ExtractedFields(source_document="Buying.msg", raw_text=REAL_MERGED_THREAD)
merged_invoice_doc = ExtractedFields(source_document="invoice_239543.pdf", raw_text="TOTAL EUR 3103.20")
result14 = verify_buying_rate([merged_thread_doc, merged_invoice_doc])
check("T14: end-to-end, the correct rate reconciles exactly with the invoice (MATCHED, not a false MISMATCH from a phantom EUR 2351 add-on)", result14.status == "MATCHED", result14)

hr("TEST 15: a real AIR 7 SEAS thread/invoice - a document-copy enumeration\n"
   "('Original HAWB (Original 1,2 and 3)') must not be misread as a price,\n"
   "and a US invoice's bare '$' grand total (no ISO currency code at all)\n"
   "must still be read as the charged total")
REAL_COPY_ENUM_THREAD = """From: Roheel Omer
Sent: 29 Aug 2026 10:00
To: Jax
Subject: RE: ASST264899

Dear Jax,

Please dispatch Original HAWB(Original 1,2 and 3) at below address and add share revised invoice by adding courier charges.

Also share scan copies of Complete set of Original HAWB.

From: Jax
Sent: 28 Aug 2026 09:00
To: Roheel Omer
Subject: RE: ASST264899

Please confirm the AWB to proceed delivery.
"""
agreed15 = extract_agreed_rate_components(REAL_COPY_ENUM_THREAD)
check("T15: 'Original HAWB (Original 1,2 and 3)' - a document-copy list, not a price - produces NO false charge component", agreed15 == [], agreed15)

REAL_US_INVOICE = """DESCRIPTION OF CHARGES QTY UOM RATE AMOUNT
Air Freight, Normal cargo 1 Lumpsum 395.00 395.00
Comprehensive Paid Status Tracking for International Shipments 1 AWB 5.00 5.00
Bank Wire Transfer Charge 1 Shipment 10.00 10.00
Amount In Words: Four Hundred Ten Dollars Only Sub Total: $410.00
Total: $410.00
"""
charged15, charged_total15, charged_ccy15 = extract_charged_components(REAL_US_INVOICE)
check("T15: a bare '$' grand total (no ISO currency code at all - 'Total: $410.00') is still read correctly, as USD", charged_total15 == 410.0 and charged_ccy15 == "USD", (charged_total15, charged_ccy15))
check("T15: the 'Sub Total: $410.00' line just above it is NOT mistaken for the grand total", charged_total15 == 410.0, charged_total15)

hr("TEST 16: a real Whale Logistics thread - the vendor's actual FINAL quote\n"
   "('Best is US 1300/20') uses 'US' (no trailing 'D') as its dollar prefix,\n"
   "and sits ABOVE (newer than) an earlier internal ask ('confirm usd\n"
   "1225/20') that must not win just because it happens to say 'usd'")
REAL_WHALE_THREAD = """From: Nowel Su
Sent: 22 Jun 2026 15:22
To: Ammara Maqsood Ghillani
Subject: RE: HOSIERY 1547432 J2605202 JINTEX CORPORATION LIMITED TAIWAN 1x20 Taoyuan

Dear Ammara
Best is US 1300/20

Thanks

Best regards,
Nowel Su

From: Ammara Maqsood Ghillani
Sent: 22 Jun 2026 09:00
To: Nowel Su
Subject: RE: HOSIERY 1547432 J2605202 JINTEX CORPORATION LIMITED TAIWAN 1x20 Taoyuan

Nowel,

Kindly check customer target and confirm usd 1225/20 and usd 30 telex.

All in 1255/-

Kind Regards,
Ammara
"""
agreed16 = extract_agreed_rate_components(REAL_WHALE_THREAD)
check("T16: the vendor's actual final quote ('Best is US 1300/20', using 'US' not 'USD') is recognized at all", agreed16 != [], agreed16)
check("T16: it reads as USD 1300.00, not the earlier 'usd 1225' internal target-rate ask", agreed16 and agreed16[0].amount == 1300.0 and agreed16[0].currency == "USD", agreed16)

whale_invoice = "TOTAL USD 1300.00"
result16 = verify_buying_rate([
    ExtractedFields(source_document="BUYING.msg", raw_text=REAL_WHALE_THREAD),
    ExtractedFields(source_document="DEBIT NOTE.pdf", raw_text=whale_invoice),
])
check("T16: end-to-end, the vendor's final US$1300 quote reconciles exactly with the debit note (MATCHED)", result16.status == "MATCHED", result16)

hr("TEST 17: a real XIAMEN TRANS-CARRY debit note - a SINGLE-line-item\n"
   "invoice that prints ONLY 'SUB TOTAL: USD 1900.00;' with no separate\n"
   "final 'TOTAL' line at all (nothing to add/deduct after the one charge,\n"
   "so there's nothing for a distinct grand-total line to say)")
REAL_XIAMEN_INVOICE = """XIAMEN TRANS-CARRY LOGISTICS CO.,LTD
DEBIT NOTE
NO. DESCRIPTION QTY UNIT CUR PRICE AMOUNT REMARK
1 Ocean Freight DEBIT 1 40HQ USD 1900.00 1900.00
SUB TOTAL: USD 1900.00;
PAYMENT INFORMATION: REMARK:
"""
charged17, charged_total17, charged_ccy17 = extract_charged_components(REAL_XIAMEN_INVOICE)
check("T17: the amount is read from 'SUB TOTAL:' when it's the ONLY total-like line in the whole document", charged_total17 == 1900.0 and charged_ccy17 == "USD", (charged_total17, charged_ccy17))

xiamen_thread = """From: Buyer
Sent: 1 Jan 2026
To: Vendor
Subject: Rate Quotation

USD 1900 confirmed.

From: Vendor
Sent: 31 Dec 2025
To: Buyer
Subject: Rate Quotation

Please confirm.
"""
result17 = verify_buying_rate([
    ExtractedFields(source_document="thread.msg", raw_text=xiamen_thread),
    ExtractedFields(source_document="DEBIT NOTE---.pdf", raw_text=REAL_XIAMEN_INVOICE),
])
check("T17: end-to-end, a single-line-item invoice with only a SUB TOTAL line still reconciles correctly (MATCHED)", result17.status == "MATCHED" and result17.charged_total == 1900.0, result17)

REAL_MULTI_LINE_INVOICE = """Freight & Ex work Zero Rated 290.00
Profit Share Zero Rated 10.00
SUBTOTAL 300.00
ADD VAT 0.00
TOTAL USD 300.00
"""
charged17b, charged_total17b, charged_ccy17b = extract_charged_components(REAL_MULTI_LINE_INVOICE)
check("T17: a real separate grand TOTAL line still wins over SUB TOTAL when BOTH are present (no regression from the fallback)", charged_total17b == 300.0, charged_total17b)

hr("TEST 18: a real BTL GLOBAL debit note - a debit/credit-styled invoice\n"
   "states its final payable figure as a standalone 'DEBIT USD 2,250.00'\n"
   "line, never using the word 'TOTAL' anywhere at all; its own 'Sub Total'\n"
   "line is unreadable anyway on the real document (every letter\n"
   "individually spaced apart - 'S u b T o t a l', a PDF kerning artifact)")
REAL_BTL_INVOICE = """BTL GLOBAL CO., LTD.
DEBIT NOTE
H B/L No Description Unit QTY Curr. Unit Price Debit Credit
BTLGS26070020 OCEAN FREIGHT B/L 1 USD 2,250.00 2,250.00
S u b T o t a l 2,250.00 0.00
DEBIT USD 2,250.00
"""
charged18, charged_total18, charged_ccy18 = extract_charged_components(REAL_BTL_INVOICE)
check("T18: the final payable amount is read from the 'DEBIT USD 2,250.00' summary line, with no 'TOTAL' wording anywhere in the document at all", charged_total18 == 2250.0 and charged_ccy18 == "USD", (charged_total18, charged_ccy18))

btl_thread = """From: Buyer
Sent: 1 Jan 2026
To: Vendor
Subject: Rate Quotation

USD 2250 confirmed.

From: Vendor
Sent: 31 Dec 2025
To: Buyer
Subject: Rate Quotation

Please confirm.
"""
result18 = verify_buying_rate([
    ExtractedFields(source_document="thread.msg", raw_text=btl_thread),
    ExtractedFields(source_document="DEBIT NOTE.pdf", raw_text=REAL_BTL_INVOICE),
])
check("T18: end-to-end, the debit/credit-styled invoice reconciles correctly (MATCHED)", result18.status == "MATCHED" and result18.charged_total == 2250.0, result18)

hr("TEST 19: a real XIAMEN TRANS-CARRY thread - the ACTUAL confirmed rate\n"
   "('MSC: $2100/40HC', a bare '$' with no 'US'/'USD' at all) for a\n"
   "10-container shipment was buried in a message padded past the old\n"
   "700-char cap by a long link-tracking signature URL, while an UNRELATED\n"
   "shipment's '$2000/40HQ' quote (a different job number entirely, merged\n"
   "into the same .msg by the mail client) must NOT win instead")
XIAMEN_UNRELATED_QUOTE = """From: Echo
Sent: 20 Jul 2026 09:00
To: Junaid
Subject: RE: 11554MKHI || FOB Qingdao to SAPT (Need direct service)

Dear Junaid

Good day

Qingdao to Karachi sapt, COSCO  usd 2000/40HQ 21days free time ETD 25-7-2026

Smile to life
Mr Echo (Overseas Dept)
Xiamen Trans-Carry logistics co.,ltd
"""
XIAMEN_REAL_CONFIRMATION = """From: Junaid Khalid
Sent: 27 Jul 2026 10:00
To: Echo
Subject: RE: RE: 11591MKHI || FOB Qingdao to SAPT (Need direct service)

Dear Echo,



Please proceed 20X40HC from Qingdao to SAPT (indirect)



MSC: $2100/40HC



21 Free days

SAPT



27th ETD



35 Days transit



Shippers Detail:



Eva

sales20@austagroup.com <mailto:sales20@austagroup.com>


 <https://linkprotect.cudasvc.com/url?a=https%3a%2f%2fmomentum.com.pk%2f&c=E,1,196suD7Y61uBaOPnqbrowS7msx_qIlEmRABLs7wYkakIZgwiDcmJp1wU-svVMnXC8GFtxluBb5uesge-JvikvJK8CTx61LyxPS5shvZ11kof&typo=1>

Junaid Khalid

Deputy Manager Pricing & Customer Service

M: +92 324 4252454

E:  Junaid.khalid@momentum.com.pk <mailto:Junaid.khalid@momentum.com.pk>

.

NOTE : The given/ offered rates are subject to change with or without prior notice due to ongoing war situation
"""
XIAMEN_MERGED_THREAD = XIAMEN_REAL_CONFIRMATION + "\n" + XIAMEN_UNRELATED_QUOTE
check("T19: the real confirmation message ('MSC: $2100/40HC') is long enough (padded by a real tracking-link signature) that it needed the raised message-length cap", len(XIAMEN_REAL_CONFIRMATION) > 700, len(XIAMEN_REAL_CONFIRMATION))
agreed19 = extract_agreed_rate_components(XIAMEN_MERGED_THREAD)
check("T19: the REAL, current job's rate (USD 2100/40HC) is the one found - not the unrelated job's USD 2000/40HQ quote merged into the same thread", agreed19 and agreed19[0].amount == 2100.0 and agreed19[0].currency == "USD" and agreed19[0].per_unit and agreed19[0].unit == "40hc", agreed19)

XIAMEN_INVOICE = """XIAMEN TRANS-CARRY LOGISTICS CO.,LTD
DEBIT NOTE
JOB NO.: TCSE2607-160 SHPT MODE: SEA EXPORT
NO. DESCRIPTION QTY UNIT CUR PRICE AMOUNT REMARK
1 Ocean Freight DEBIT 10 40HQ USD 2100.00 21000.00
SUB TOTAL: USD 21000.00;
ETA: 2026-09-17 QTY OF CTNR: 10*40HQ
"""
result19 = verify_buying_rate([
    ExtractedFields(source_document="thread.msg", raw_text=XIAMEN_MERGED_THREAD),
    ExtractedFields(source_document="Debit note.pdf", raw_text=XIAMEN_INVOICE),
])
check("T19: end-to-end, the per-container rate x the invoice's own container count (2100 x 10) reconciles exactly (MATCHED)", result19.status == "MATCHED" and result19.agreed_total == 21000.0 and result19.charged_total == 21000.0, result19)

hr("TEST 20: code-review regression - a bare '$' RESTATING an invoice's own\n"
   "total in a forwarding note ('Total' + a full-width Chinese colon\n"
   "(U+FF1A), common in correspondence with Chinese vendors, + '$10961.88')\n"
   "must NOT be added on top of the itemized charges as a NEW charge")
REAL_THREAD_WITH_RESTATED_TOTAL = "Dear all\nEnclosed debit note for your ref.\nTotal：$10961.88"
agreed20 = extract_agreed_rate_components(REAL_THREAD_WITH_RESTATED_TOTAL)
check("T20: a bare '$' amount immediately preceded by 'Total' (any separator, including a full-width colon) is NOT captured as an 'Additional Charge'", agreed20 == [], agreed20)

hr("TEST 21: a real Grand Forwarding (Taipei) thread - a Taiwan-based\n"
   "vendor's own Outlook renders quoted reply headers in Traditional\n"
   "Chinese (the words for From/Sent/Subject) instead of English - the\n"
   "real thread's newest reply used English headers, but its two older,\n"
   "quoted messages were entirely in Chinese, so only 1 of the 3 header\n"
   "blocks was ever recognized (2 are required just to detect this as a\n"
   "correspondence thread at all)")
_CN_FROM, _CN_SENT, _CN_TO, _CN_SUBJECT = "寄件者", "寄件日期", "收件者", "主旨"
REAL_GRAND_THREAD = (
    "Dear Felin,\n\nPlease proceed on TG earliest available flight.\n\n"
    "Junaid Khalid\n\n"
    "From: Felin <felin@grandtwn.com.tw>\n"
    "Sent: Thursday, 13 August 2026 1:47 pm\n"
    "To: Junaid Khalid <Junaid.khalid@momentum.com.pk>\n"
    "Subject: RE: SS''27-BULK-CF ZIPPER-PLM# 80040740\n\n"
    "Hi Junaid\n\nRate as below for your reference.\n\n"
    "Please consider USD 25 for small cargo handling fee, thanks!\n\n"
    "Grand Forwarding Ltd.\n\n"
    f"{_CN_FROM}: Felin <felin@grandtwn.com.tw>\n"
    f"{_CN_SENT}: Thursday, August 13, 2026 4:17 PM\n"
    f"{_CN_TO}: 'Junaid Khalid' <Junaid.khalid@momentum.com.pk>\n"
    f"{_CN_SUBJECT}: RE: SS''27-BULK-CF ZIPPER-PLM# 80040740\n\n"
    "Hi Junaid\n\nGood day! Well received, working on it and will get back asap :)\n\n"
    "Grand Forwarding Ltd.\n\n"
    f"{_CN_FROM}: Junaid Khalid <Junaid.khalid@momentum.com.pk>\n"
    f"{_CN_SENT}: Thursday, August 13, 2026 4:14 PM\n"
    f"{_CN_TO}: Felin <felin@grandtwn.com.tw>\n"
    f"{_CN_SUBJECT}: SS''27-BULK-CF ZIPPER-PLM# 80040740\n\n"
    "Dear Felin,\n\nPlease share your quotation.\n"
)
check("T21: the thread is correctly detected DESPITE 2 of its 3 header blocks being in Traditional Chinese", is_correspondence_thread(REAL_GRAND_THREAD), None)
msgs21 = _split_messages(REAL_GRAND_THREAD)
check("T21: it splits into the newest reply plus all 3 quoted messages (4 total), not just the 1 segment an English-only header search would have found", len(msgs21) == 4, len(msgs21))

hr("TEST 22: a real GRAND FORWARDING debit note - its grand total line reads\n"
   "'** TOTAL CHARGE : USD 267.68' - 'CHARGE' as the bridging word between\n"
   "'TOTAL' and the figure, not 'AMOUNT' (the only variant recognized so far)")
REAL_GRAND_INVOICE = """DEBIT NOTE
HAWB NO DESCRIPTION DEBIT CREDIT
GFT-8174105 LHE 9CTNS 64.0KGS USD 267.68
C.C. FEE USD 11.00
PROFIT SHARE USD 25.00
AIR FREIGHT USD3.62/KGx64KG USD 231.68
** TOTAL CHARGE : USD 267.68
"""
charged22, charged_total22, charged_ccy22 = extract_charged_components(REAL_GRAND_INVOICE)
check("T22: 'TOTAL CHARGE :' is recognized as the grand total, same as 'TOTAL'/'TOTAL AMOUNT'", charged_total22 == 267.68 and charged_ccy22 == "USD", (charged_total22, charged_ccy22))

hr("TEST 23: direct-confirmation fallback - a multi-carrier rate-comparison\n"
   "table with no single clearly-chosen rate (structured extraction alone\n"
   "would give up with UNABLE_TO_VERIFY), but the invoice's own total is\n"
   "separately restated in plain prose elsewhere in the same thread")
REAL_MULTI_CARRIER_THREAD = """From: Ops Desk <ops@buyer.com>
Sent: Monday, August 3, 2026 9:10 AM
To: Pricing <pricing@vendor.com>
Subject: FW: HAWB confirmation

""" + ("This message and any attachments are confidential and intended solely for the addressee. " * 20) + """

FYI the total shipment cost is USD 585.40, please invoice accordingly.

From: Pricing <pricing@vendor.com>
Sent: Friday, July 31, 2026 4:45 PM
To: Ops Desk <ops@buyer.com>
Subject: RE: Rate request - DXB to KHI

Please find below rate comparison for your review:

EK: USD 3.10/Kg
QR: USD 3.25/Kg
TK: USD 2.95/Kg
CX: USD 3.40/Kg

Kindly advise which carrier to proceed with.

From: Ops Desk <ops@buyer.com>
Sent: Friday, July 31, 2026 2:00 PM
To: Pricing <pricing@vendor.com>
Subject: Rate request - DXB to KHI

Please share your best rates for this lane.
"""
REAL_MULTI_CARRIER_INVOICE = """DEBIT NOTE
HAWB NO DESCRIPTION AMOUNT
AIR FREIGHT USD 560.40
HANDLING FEE USD 25.00
TOTAL: USD 585.40
"""
multi_thread_doc = ExtractedFields(source_document="thread.msg", raw_text=REAL_MULTI_CARRIER_THREAD)
multi_invoice_doc = ExtractedFields(source_document="DN.pdf", raw_text=REAL_MULTI_CARRIER_INVOICE)
result23 = verify_buying_rate([multi_thread_doc, multi_invoice_doc])
check("T23: a comparison table with no single chosen rate would leave structured extraction unable to resolve a flat agreed total on its own", extract_agreed_rate_components(REAL_MULTI_CARRIER_THREAD) == [] or all(c.per_unit for c in extract_agreed_rate_components(REAL_MULTI_CARRIER_THREAD)), extract_agreed_rate_components(REAL_MULTI_CARRIER_THREAD))
check("T23: status is MATCHED via the direct-confirmation fallback (the invoice's own total is restated in plain prose in the thread)", result23.status == "MATCHED", result23)
check("T23: details explain the total was confirmed directly, not reconstructed component by component", "stated directly in the correspondence" in result23.details, result23.details)

hr("TEST 24: the direct-confirmation fallback must NEVER fire on a near-miss -\n"
   "only the EXACT charged figure counts as confirmation, not a merely\n"
   "similar number elsewhere in the same thread")
REAL_NEAR_MISS_THREAD = """From: Ops Desk <ops@buyer.com>
Sent: Monday, August 3, 2026 9:10 AM
To: Pricing <pricing@vendor.com>
Subject: FW: HAWB confirmation

FYI the total shipment cost is USD 585.90, please invoice accordingly.

From: Pricing <pricing@vendor.com>
Sent: Friday, July 31, 2026 4:45 PM
To: Ops Desk <ops@buyer.com>
Subject: RE: Rate request - DXB to KHI

Please find below rate comparison for your review:

EK: USD 3.10/Kg
QR: USD 3.25/Kg

Kindly advise which carrier to proceed with.

From: Ops Desk <ops@buyer.com>
Sent: Friday, July 31, 2026 2:00 PM
To: Pricing <pricing@vendor.com>
Subject: Rate request - DXB to KHI

Please share your best rates for this lane.
"""
near_miss_thread_doc = ExtractedFields(source_document="thread.msg", raw_text=REAL_NEAR_MISS_THREAD)
result24 = verify_buying_rate([near_miss_thread_doc, multi_invoice_doc])
check("T24: a merely SIMILAR figure (585.90 vs the invoice's real 585.40) does NOT trigger a false MATCH", result24.status != "MATCHED", result24)

hr("TEST 25: a real SHENZHEN YDMT debit note - the container count needed to\n"
   "turn the agreed per-container rate (USD 1860/40HQ) into a flat total\n"
   "is stated as plain prose ('VOLUME: 5x40'HQ', apostrophe marking feet),\n"
   "never under a 'QTY OF CTNR:' label at all")
REAL_YDMT_INVOICE = (
    "SHENZHEN YDMT SHIPPING CO.,LTD\n"
    "Debit note\n"
    "TO : MOMENTUM LOGISTICS LTD Inv DATE：2026-09-01\n"
    "VSLVOY: INTERASIA AMPLIFY/W016 INV NO: YMDBN26090001\n"
    "P.O.L： SHANGHAI,CHINA ETD: 2026-08-08\n"
    "MBL NO： EGLV150600055888 HBL: GDWV26071513\n"
    "VOLUME: 5x40'HQ CNTR NO: EGSU1892103,\n"
    "TXGU5544279,\n"
    "EGSU1646250,\n"
    "EGHU9808287\n"
    "TLLU7971745\n"
    "(5X40`HC)\n"
    "JOB NO Description Expense remarks Currency Unit Price Quantity Amount\n"
    "YDMT26070028 OCEAN FREIGHT USD 1,860.00 X 5 9,300.00\n"
    "Total: USD 9,300.00\n"
)
ydmt_thread = (
    "From: Buyer\n"
    "Sent: 1 Jan 2026\n"
    "To: Vendor\n"
    "Subject: Booking Confirmation - 5 x 40HQ - Shanghai to Karachi\n\n"
    "Rate: USD 1860/40HQ confirmed.\n\n"
    "From: Vendor\n"
    "Sent: 31 Dec 2025\n"
    "To: Buyer\n"
    "Subject: Booking Confirmation\n\n"
    "Please quote your best rate.\n"
)
result25 = verify_buying_rate([
    ExtractedFields(source_document="thread.msg", raw_text=ydmt_thread),
    ExtractedFields(source_document="DEBIT NOTE.pdf", raw_text=REAL_YDMT_INVOICE),
])
check("T25: the container count (5) is read from 'VOLUME: 5x40'HQ' with no 'QTY OF CTNR' label at all", result25.agreed_total == 9300.0, result25.agreed_total)
check("T25: end-to-end, the per-container rate x count (1860 x 5) reconciles exactly with the invoice (MATCHED)", result25.status == "MATCHED", result25)

hr("TEST 26: a real SPEDICON invoice - the grand total is NEVER labelled\n"
   "'Total'/'Debit' at all, only spelled out in words on its own row\n"
   "('FORTY SIX THOUSAND NINE HUNDRED AND TWENTY SEVEN RUPEES ONLY'), with\n"
   "the numeral split by a PDF kerning artifact ('4 6,927'). The currency\n"
   "itself only appears as the word 'RUPEES' inside the phrase - no ISO\n"
   "code or '$' anywhere near the number at all.")
REAL_SPEDICON_WORDS_INVOICE = (
    "SPEDICON FREIGHT AND LOGISTICS\n"
    "Office # 320,3rd Floor Century Tower Kalma chowk ,Gulberg-II, Lahore.\n"
    "INVOICE\n"
    "BL NO LLLKHI26715663KHI INVOICE # SC508\n"
    "PARTICULARS AMOUNT RS.\n"
    "EX.RATE\n"
    "ALL IN AGREED $135 281 37,935\n"
    "EL FEE $32 281 8,992\n"
    "FORTY SIX THOUSAND NINE HUNDRED AND TWENTY SEVEN RUPEES ONLY 4 6,927\n"
)
charged26, charged_total26, charged_ccy26 = extract_charged_components(REAL_SPEDICON_WORDS_INVOICE)
check("T26: the grand total is read from the amount-in-words line (46,927), not left unreadable just because no 'Total'/'Debit' label exists anywhere", charged_total26 == 46927.0, charged_total26)
check("T26: currency is read as PKR from the word 'RUPEES' inside the phrase itself, with no ISO code or '$' anywhere near the number", charged_ccy26 == "PKR", charged_ccy26)

hr("TEST 27: a real WORLD JAGUAR invoice - the grand total line reads\n"
   "'GRAND TOTAL: USD566.80' with ZERO space between the currency code\n"
   "and the amount (a flattened-extraction artifact), and a per-Kg air\n"
   "freight rate (USD 2.15/Kg confirmed in the correspondence) must be\n"
   "correctly computed against the invoice's own chargeable weight\n"
   "(166 Kg) to reveal a REAL mismatch against unconfirmed extra charges\n"
   "(Handling/DOC/THC/Pickup, never mentioned anywhere in the thread)")
REAL_JAGUAR_INVOICE = (
    "WORLD JAGUAR LOGISTICS (TIANJIN) INC.\n"
    "INVOICE\n"
    "MESSRS: MOMENTUMLOGISTICS(PRIVATE)LIMITED REF: TJROTAE26080082-D1\n"
    "MAWBNO. 784-85663200 VOLUME:0.1800CBM\n"
    "INVOICEDATE: 08/23/2026\n"
    "GROSSWEIGHT: 166KGS CHARGEABLEWEIGHT:166.0 KGS 1CBM=167KGS\n"
    "HAWBNO. FREIGHT BALANCE\n"
    "ITEMS RATE/CHARGE CHARGEABLEWEIGHT REVENUE COST DUE\n"
    "JWJ26080265\n"
    "AIRFREIGHT 2.15 166 356.90\n"
    "HANDLING 10 1 10.00\n"
    "CHARGE\n"
    "DOC 80 1 80.00\n"
    "THC 30 1 30.00\n"
    "PICKUP 65 1 65.00\n"
    "STORAGE 0.05*3 166 24.90\n"
    "CHARGES\n"
    "GRAND TOTAL: USD566.80 0.00 566.80\n"
    "BALANCE DUE TO:WORLD JAGUAR LOGISTICS(TIANJIN) INC. USD 566.80\n"
)
charged27, charged_total27, charged_ccy27 = extract_charged_components(REAL_JAGUAR_INVOICE)
check("T27: the grand total is read despite ZERO space between 'USD' and the amount ('USD566.80')", charged_total27 == 566.80 and charged_ccy27 == "USD", (charged_total27, charged_ccy27))

jaguar_thread = (
    "From: Roheel Omer <roheel.omer@momentum.com.pk>\n"
    "Date: 2026-08-21 19:08\n"
    "To: Lexi Liu <overseas-air@worldjaguar.com>\n"
    "Subject: Re: RE: 21836MLHE || BY AIR CHINA KE NEEDLES\n\n"
    "Dear Lexi,\n\n"
    "Your profit share is USD: 10/- for this shipment.\n\n"
    "Kind Regards,\n\n"
    "From: Esther Xu <esther-tj@worldjaguar.com>\n"
    "Sent: Friday, 31 July 2026 4:43 pm\n"
    "To: Junaid Khalid <Junaid.khalid@momentum.com.pk>\n"
    "Subject: 21836MLHE || BY AIR CHINA KE NEEDLES\n\n"
    "Hi Junaid,\n\n"
    "Currently space after 11 Aug flight.\n"
    "Updated rate as follows\n\n"
    "CZ PVG-CAN-LHE Q100 1:500 USD2.15/KG--for loose cartons\n\n"
    "Pls help check if we could proceed.\n"
)
result27 = verify_buying_rate([
    ExtractedFields(source_document="thread.msg", raw_text=jaguar_thread),
    ExtractedFields(source_document="INV_TJROTAE26080082-D1.pdf", raw_text=REAL_JAGUAR_INVOICE),
])
check("T27: the per-Kg air freight rate IS computed against the invoice's own chargeable weight (2.15 x 166 = 356.90), not left unresolved", result27.agreed_total == 366.90, result27.agreed_total)
check("T27: end-to-end, a REAL mismatch against unconfirmed extra charges is caught (not silently absorbed into a false MATCH)", result27.status == "MISMATCH", result27)

hr("TEST 28: a real CIMC GOLD WIDE thread - a SHORT, genuine 2-message\n"
   "exchange ('Agreed rate: cosco usd 2800/40' replied to with just\n"
   "'Received with thanks') has only ONE quoted header block (the newest\n"
   "reply has no header of its own), which used to require 2+ blocks to\n"
   "even be recognized as correspondence at all - buying_rate_verification\n"
   "was returning nothing whatsoever for a real, genuine negotiation")
REAL_CIMC_THREAD = (
    "Dear Junaid,\n\n"
    "Received with thanks\n\n"
    "2026-08-13\n"
    "________________________________\n\n"
    "Best Regards\n"
    "Ms.Missy/Sales\n"
    "CIMC GOLDWIDE TECHNOLOGY LOGISTICS GROUP CO.,LTD\n\n"
    "From: Junaid Khalid <Junaid.khalid@momentum.com.pk>\n"
    "Date: 2026-08-13 18:15\n"
    "To: missy.song@cimcwetrans.com\n"
    "CC: Burhan Bashir <burhan.bashir@momentum.com.pk>\n"
    "Subject: Fengshu - August 2026 dispatch Requirements - Pakistan PO 1025434 & PO 1025435 || 11844MKHI\n\n"
    "Dear Missy,\n\n"
    "Please proceed the subject shipment from Wuhan 1x40\n\n"
    "POL: Wuhan\n\n"
    "Agreed rate: cosco usd 2800/40 with 14days , vllid to 18th-20th\n\n"
    "ETD: 22nd Aug\n\n"
    "BR\n"
    "Xiaoyun Liu\n"
)
check("T28: a genuine 2-message exchange (1 quoted header block) IS recognized as correspondence, not requiring 2+ blocks", is_correspondence_thread(REAL_CIMC_THREAD), None)

hr("TEST 29: the same real CIMC GOLD WIDE debit note - the grand total\n"
   "line reads 'Total' + a full-width Chinese colon + 'USD=2800' - a\n"
   "literal '=' sign glued directly between the currency code and the\n"
   "amount, neither a recognized separator before this fix")
REAL_CIMC_INVOICE = (
    "CIMC GOLD WIDE TECHNOLOGY LOGISTICS GROUP CO., LIMITED\n"
    "DEBIT NOTE\n"
    "TO： Momentum Logistics (Private) Limited INV NO： FYSZSE26080165202\n"
    "CNTR NO TCNU6317600/CW371446 CNTR TYPE/Volume TCNU6317600 (1X40HQ)\n"
    "CHARGES AR/AP PCS UNIT PRICE CURR TOTAL REMARK\n"
    "OCEAN FREIGHT AR 01 container 2800 USD 2800\n"
    "type\n"
    "USD：2800\n"
    "Total：USD=2800\n"
)
charged29, charged_total29, charged_ccy29 = extract_charged_components(REAL_CIMC_INVOICE)
check("T29: the grand total is read despite a full-width colon AND a literal '=' glued between currency and amount ('Total' + fullwidth-colon + 'USD=2800')", charged_total29 == 2800.0 and charged_ccy29 == "USD", (charged_total29, charged_ccy29))

result28 = verify_buying_rate([
    ExtractedFields(source_document="thread.msg", raw_text=REAL_CIMC_THREAD),
    ExtractedFields(source_document="DEBIT NOTE.pdf", raw_text=REAL_CIMC_INVOICE),
])
check("T28: end-to-end, the short 2-message thread's agreed rate reconciles exactly with the debit note (MATCHED)", result28.status == "MATCHED", result28)

hr("TEST 30: a real FINNFREIGHT OY thread - a vendor's own rate table ends\n"
   "in 'Total' + European-decimal amount + a bare Euro symbol ('434,30'\n"
   "+ the euro sign, comma as decimal point, no ISO code at all), with\n"
   "the itemized breakdown (Airfreight/Awa/Chc/Scc/Arex/Hand/etc, each\n"
   "its own euro-tagged line, on its own separate line - a real pdfplumber\n"
   "table-cell layout, not one flattened line) directly above it as real\n"
   "itemization evidence")
REAL_FINNFREIGHT_QUOTE = """From: Anton Hedstrom <anton.hedstrom@finnfreight.fi>
Sent: Wednesday, 1 July 2026 3:27 pm
To: Junaid Khalid <Junaid.khalid@momentum.com.pk>
Subject: VS: Order ref. FP000539S/2025-COJOT

Hello,

General and stackable cargo

Charge

KG

€

Total

Airfreight

130

1,20 €

156,00 €

Awa (Airwaybillfee)

1

23,30 €

23,30 €

Chc (Airport term)

1

15,00 €

15,00 €

Scc (X-ray)

1

15,00 €

15,00 €

Arex (customs exit)

1

25,00 €

25,00 €

Hand

1

40,00 €

40,00 €

Pick up

1

80,00 €

80,00 €

Airport transfer

1

35,00 €

35,00 €

Total

		434,30 €

Payment term in advance / WCA+Coop members 30 days.
"""
REAL_FINNFREIGHT_INVOICE = """No: Description Quantity Unit price Currency VAT-% Total
1 AIRFREIGHT 130 KG 1,20 EUR 0,00 156,00
2 AWA (AIRWAYBILLFEE) 1 PCS 23,30 EUR 0,00 23,30
Account information Net amount 434,30 EUR
To be paid 434,30 EUR
"""
agreed30 = extract_agreed_rate_components(REAL_FINNFREIGHT_QUOTE)
check("T30: the vendor's own quote total is read despite European-decimal format and a bare Euro symbol suffix", len(agreed30) == 1 and agreed30[0].amount == 434.3 and agreed30[0].currency == "EUR", agreed30)
charged30, charged_total30, charged_ccy30 = extract_charged_components(REAL_FINNFREIGHT_INVOICE)
check("T30: the debit note's total is read from 'To be paid' - no 'Total'/'Debit' label exists anywhere in this document at all", charged_total30 == 434.3 and charged_ccy30 == "EUR", (charged_total30, charged_ccy30))
result30 = verify_buying_rate([
    ExtractedFields(source_document="BUYING.msg", raw_text=REAL_FINNFREIGHT_QUOTE),
    ExtractedFields(source_document="DEBIT NOTE.pdf", raw_text=REAL_FINNFREIGHT_INVOICE),
])
check("T30: end-to-end, the vendor's own quoted total reconciles exactly with the debit note (MATCHED)", result30.status == "MATCHED", result30)

hr("TEST 31: a real QUICK CARGO (German forwarder) thread - a per-Kg rate\n"
   "is confirmed as '2.59 EUR/KG' (currency AFTER the amount, the reverse\n"
   "of the usual 'EUR 2.59' direction) in a message padded past the old\n"
   "message-length cap by a huge ADSp-2017/GDPR legal disclaimer footer\n"
   "(a real German forwarder's mandatory footer, not unusual padding) -\n"
   "the rate confirmation itself sits at the very START of the message,\n"
   "well before the disclaimer, so it must still be found")
_QC_DISCLAIMER = ("QCS-Quick Cargo Service GmbH, Sitz: Cargo City Sued, Frankfurt. Terms and Conditions apply per ADSp 2017. " * 20)
REAL_QC_THREAD = (
    "From: Yusuf Keles | QCS <yusuf.keles@quick-cargo-service.de>\n"
    "Sent: Thursday, August 13, 2026 7:09 PM\n"
    "To: Roheel Omer <roheel.omer@momentum.com.pk>\n"
    "Subject: AW: Request for Perifil PA/S 60 Trial Samples [ML-11787MKHI-A3]\n\n"
    "Dear Roheel,\n\npls find below the rate and confirm the airline so we can proceed.\n\n"
    "KHI\n\nQR\n\n2.59 EUR/KG\n\n"
    + _QC_DISCLAIMER
)
REAL_QC_INVOICE = (
    "Pieces: 1 Gross / Chrgbl.: 124 kg / 175 kg\n"
    "AF Air Freight 632.65 EUR NT\n"
    "Total amount 632.65 EUR\n"
)
agreed31 = extract_agreed_rate_components(REAL_QC_THREAD)
check("T31: the per-Kg rate is read despite the currency coming AFTER the amount ('2.59 EUR/KG', not 'EUR 2.59')", agreed31 and agreed31[0].amount == 2.59 and agreed31[0].currency == "EUR" and agreed31[0].per_unit, agreed31)
check("T31: the rate confirmation is found DESPITE the message being padded past the old whole-message length cap by a real legal disclaimer footer", len(REAL_QC_THREAD) > 1500 and bool(agreed31), len(REAL_QC_THREAD))
result31 = verify_buying_rate([
    ExtractedFields(source_document="AW.msg", raw_text=REAL_QC_THREAD),
    ExtractedFields(source_document="DN SH.pdf", raw_text=REAL_QC_INVOICE),
])
check("T31: the per-Kg rate is computed against the invoice's own 'Chrgbl.' (chargeable weight) abbreviation - 2.59 x 175 = 453.25, not left unresolved", result31.agreed_total == 453.25, result31.agreed_total)

hr("TEST 32: a real QUICK CARGO thread - a 4-carrier rate-COMPARISON table\n"
   "(QR/EK/TK/QR again, each its own per-Kg rate) with no way to tell\n"
   "which carrier was actually chosen must NOT have any ONE of its rates\n"
   "picked at random as if it were a confirmed figure")
REAL_QC_COMPARISON_TABLE = """Please find below our current air rates including local charges.

KHI

QR

2.59 EUR/KG

284,50 EUR

KHI

EK

3.31 EUR/KG

363,70 EUR

KHI

TK

2.44 EUR/KG

268,81 EUR
"""
agreed32 = extract_agreed_rate_components(REAL_QC_COMPARISON_TABLE)
check("T32: a multi-carrier comparison table with several DIFFERENT per-Kg rates yields NO confirmed component (never guesses which one was chosen)", agreed32 == [], agreed32)

hr("TEST 33: a real OOCL LOGISTICS rate confirmation - a SINGLE, un-replied\n"
   "email ('Please note below freight...') with NO quoted 'From:/Sent:/\n"
   "Subject:' history at all, so is_correspondence_thread's header-block\n"
   "check correctly finds nothing; the company's own consistent filename\n"
   "convention ('BUYING.msg') is the only signal this is a rate\n"
   "confirmation at all. Also: bare 'Freight' (no qualifying phrase) is a\n"
   "real label, the container suffix uses a CURLY apostrophe (U+2019,\n"
   "'40' hc' - a real Microsoft Word/Outlook autocorrect artifact, not the\n"
   "straight one already supported) plus a space before the letters, and\n"
   "'Doc + Seal + CRO (USD 50 + 3 + 3)' sums THREE sub-charges under one\n"
   "combined label, not just the first")
REAL_OOCL_BUYING = "Dear Sajjad\n\nPlease note below freight. \n\nPOD: Colombo \nFreight: USD 415 / 40’ hc\nLocal : Doc + Seal + CRO (USD 50 + 3 + 3 )\nValid : till 31 Aug 2026\n"
REAL_OOCL_INVOICE = """DEBIT NOTE
Container: 1x40HC
Freight USD 415.00
Doc USD 50.00
Seal USD 3.00
CRO USD 3.00
Total USD 471.00
"""
check("T33: is_correspondence_thread correctly finds no header blocks in a single un-replied email (proving the filename fallback is what's actually being tested)", not is_correspondence_thread(REAL_OOCL_BUYING), None)
result33 = verify_buying_rate([
    ExtractedFields(source_document="BUYING.msg", raw_text=REAL_OOCL_BUYING),
    ExtractedFields(source_document="DEBIT NOTE.pdf", raw_text=REAL_OOCL_INVOICE),
])
check("T33: buying_rate_verification activates via the 'BUYING.msg' filename convention despite no reply-chain headers at all (previously returned nothing whatsoever)", result33 is not None, result33)
check("T33: bare 'Freight' (no 'Air'/'charges' qualifier) is read as a real label (415.00)", result33 and any(c.label == "Freight" and c.amount == 415.0 for c in result33.agreed_components), result33.agreed_components if result33 else None)
check("T33: 'Doc + Seal + CRO (USD 50 + 3 + 3)' sums to 56.00 under 'Local', not just the first addend (50)", result33 and any(c.label == "Local" and c.amount == 56.0 for c in result33.agreed_components), result33.agreed_components if result33 else None)
check("T33: end-to-end, the confirmed rate (415 + 56) reconciles exactly with the debit note's own total (MATCHED)", result33 and result33.status == "MATCHED", result33)

hr("TEST 34: _repair_mojibake - a real Chinese vendor's .msg thread had one\n"
   "nested/quoted leg mis-decoded by extract_msg (UTF-8 bytes read as\n"
   "cp1252), turning a full-width colon and comma into unmistakable\n"
   "multi-character garbage. A WHOLE-STRING round-trip fix is unsafe\n"
   "since the SAME document also has genuinely correct wide Unicode text\n"
   "that can't survive a cp1252 round-trip at all - only the actual\n"
   "corrupted SPANS may be repaired, never the surrounding real content")
# Built by encoding the REAL character as UTF-8 then wrongly decoding
# those bytes as cp1252 - exactly the corruption extract_msg produced,
# without needing the already-corrupted bytes typed directly here.
_real_colon = "："  # the correct, real full-width colon
_mojibake_colon = _real_colon.encode("utf-8").decode("cp1252")
corrupted_text = f"Dear all\nEnclosed debit note for your ref.\nTotal{_mojibake_colon}$6887\n"
fixed_text = _repair_mojibake(corrupted_text)
check("T34: a real full-width-colon mojibake span is repaired back to the correct character", fixed_text == f"Dear all\nEnclosed debit note for your ref.\nTotal{_real_colon}$6887\n", (corrupted_text, fixed_text))
check("T34: plain ASCII text with no mojibake at all passes through completely unchanged", _repair_mojibake("Freight: USD 415.00\n") == "Freight: USD 415.00\n", None)
check("T34: genuinely correct, non-mojibake wide Unicode text is left untouched, not corrupted by an attempted repair", _repair_mojibake("专业，让物流变得简单") == "专业，让物流变得简单", _repair_mojibake("专业，让物流变得简单"))

hr("TEST 35: a real SHENZHEN XPA thread - the word 'FREIGHT' happens to\n"
   "appear in an email SUBJECT line right next to a totally unrelated PO\n"
   "number ('...FOR FREIGHT | EPTL-CHINA | 5243001112 | FCA SHANGHAI...'),\n"
   "which the bare 'Freight' label (no currency token at all nearby) read\n"
   "as if it were a $5.2 BILLION freight charge - a real, severe\n"
   "regression from adding bare 'Freight' as a label at all")
REAL_XPA_SUBJECT_LINE = "Subject: RE: Re: INVITATION FOR BID FOR FREIGHT | EPTL-CHINA | 5243001112 | FCA SHANGHAI AIRPORT || 11859MKHI\n"
agreed35 = extract_agreed_rate_components(REAL_XPA_SUBJECT_LINE)
check("T35: an unrelated PO number sitting near 'FREIGHT' in a subject line is NOT read as a multi-billion-dollar charge", not any(c.amount > 1_000_000 for c in agreed35), agreed35)

hr("TEST 36: _charged_total_confirmed_in_thread - a whole-dollar amount is\n"
   "very often written with NO decimal places at all on a real invoice or\n"
   "email ('Total: $6887', not 'Total: $6887.00') - previously only the\n"
   "'.00'-suffixed form was ever recognized as a match")
check("T36: a bare whole-dollar restated total ('$6887', no decimals) IS recognized as confirming the same charged figure", _charged_total_confirmed_in_thread("Total: $6887", 6887.0), None)

hr("TEST 37: end-to-end, the real SHENZHEN XPA case combining all three\n"
   "fixes above - once the mojibake is repaired, the restated total line\n"
   "(full-width colon, no decimal places) correctly confirms the\n"
   "invoice's own total directly (T20's exclusion still correctly keeps\n"
   "it from being double-counted as a NEW component), and the garbage\n"
   "PO-number 'Freight' charge no longer appears at all")
REAL_XPA_THREAD_REPAIRED = (
    "From: A <a@momentum.com.pk>\nSent: Monday, 1 Jan 2026\nTo: B\n"
    "Subject: RE: Re: INVITATION FOR BID FOR FREIGHT | EPTL-CHINA | 5243001112 | FCA SHANGHAI AIRPORT\n\n"
    f"Dear all\nEnclosed debit note for your ref.\nTotal{_real_colon}$6887\n\n"
    "From: A <a@momentum.com.pk>\nSent: Sunday, 31 Dec 2025\nTo: B\n"
    "Subject: RE: Re: INVITATION FOR BID FOR FREIGHT | EPTL-CHINA | 5243001112 | FCA SHANGHAI AIRPORT\n\n"
    "Please consider Original HAWB Charges USD: 15/- and A/F: USD: 3.2/Kg approved.\n"
)
REAL_XPA_INVOICE_REPAIRED = "DEBIT NOTE\nGROSS WEIGHT: 2060.0 KGS\nAIR FREIGHT USD 3.2/KG X 2060.00 EX RATE 1.00 USD 6592.00\nORIGINAL HAWB USD 15.00\nTOTAL AMOUNT: USD 6887.00\n"
agreed37 = extract_agreed_rate_components(REAL_XPA_THREAD_REPAIRED)
check("T37: no billion-dollar garbage 'Freight' component from the subject line's PO number", not any(c.amount > 1_000_000 for c in agreed37), agreed37)
result37 = verify_buying_rate([
    ExtractedFields(source_document="BUYING.msg", raw_text=REAL_XPA_THREAD_REPAIRED),
    ExtractedFields(source_document="DEBIT NOTE.pdf", raw_text=REAL_XPA_INVOICE_REPAIRED),
])
check("T37: end-to-end, the real case reconciles exactly once the mojibake is repaired (MATCHED)", result37.status == "MATCHED", result37)

print(f"\n\n=== BUYING RATE TEST RESULTS: {len(PASS)} passed, {len(FAIL)} failed ===")
if FAIL:
    print("FAILED:", FAIL)
    sys.exit(1)
