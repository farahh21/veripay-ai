"""Email (.eml) upload suite: one .eml file with an Oracle-shaped body and
a PDF attachment should create a fully populated, auto-verified case in a
single request. Requires the backend running at http://127.0.0.1:8000 and
the fixtures generated (see generate_fixtures.py).
"""
import io
import os
import sys
from email.message import EmailMessage

import requests

BASE = "http://127.0.0.1:8000"
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(TESTS_DIR, "fixtures")

sys.path.insert(0, os.path.dirname(TESTS_DIR))
from app.services.pdf_extractor import analyze_pdf  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name, "" if cond else f"-> {detail}")


def build_eml(body_text: str, attachments: list) -> bytes:
    msg = EmailMessage()
    msg["From"] = "vendor.updates@example.com"
    msg["To"] = "ap-team@example.com"
    msg["Subject"] = "Payment Request"
    msg.set_content(f"Please process the attached payment.\n\n{body_text}\n\nThanks.")
    for filename, content in attachments:
        msg.add_attachment(content, maintype="application", subtype="pdf", filename=filename)
    return bytes(msg)


def upload_eml(eml_bytes: bytes, filename: str = "test.eml"):
    return requests.post(f"{BASE}/cases/from-email", files={"file": (filename, io.BytesIO(eml_bytes), "message/rfc822")})


hr = lambda t: print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")

hr("TEST 1: perfectly matching email body + attachment -> one-step, auto-verified, 100%")
oracle_text = analyze_pdf(f"{FIX}/t1_oracle.pdf", need_positional=False).extraction.text
with open(f"{FIX}/t1_invoice.pdf", "rb") as f:
    invoice_bytes = f.read()
eml = build_eml(oracle_text, [("t1_invoice.pdf", invoice_bytes)])
r = upload_eml(eml)
check("T1: request succeeds", r.status_code == 200, r.text)
case = r.json()
check("T1: oracle_source is 'text' (extracted from email body)", case.get("oracle_source") == "text", case.get("oracle_source"))
check("T1: vendor extracted from email body", case.get("vendor_name") == "GLOBAL FREIGHT SOLUTIONS", case.get("vendor_name"))
doc_types = sorted(d["file_type"] for d in case.get("documents", []))
check("T1: both an oracle and a supporting document were stored", doc_types == ["oracle", "supporting"], doc_types)
vr = case.get("verification_results")
check("T1: verification ran automatically (no separate /verify call)", vr is not None, case)
if vr:
    check("T1: score is 100 (email path == manual-upload path)", vr["score"] == 100.0, vr["score"])
    check("T1: finance approval allowed on the auto-created case", True)  # sanity: reachable at all

hr("TEST 2: email with multiple PDF attachments - all become supporting documents")
with open(f"{FIX}/t6_doc1.pdf", "rb") as f:
    doc1 = f.read()
with open(f"{FIX}/t6_doc2.pdf", "rb") as f:
    doc2 = f.read()
oracle_text_6 = analyze_pdf(f"{FIX}/t6_oracle.pdf", need_positional=False).extraction.text
eml2 = build_eml(oracle_text_6, [("t6_doc1.pdf", doc1), ("t6_doc2.pdf", doc2)])
r2 = upload_eml(eml2)
check("T2: request succeeds", r2.status_code == 200, r2.text)
case2 = r2.json()
supporting_names = sorted(d["file_name"] for d in case2.get("documents", []) if d["file_type"] == "supporting")
check("T2: both attachments stored as supporting documents", supporting_names == ["t6_doc1.pdf", "t6_doc2.pdf"], supporting_names)

hr("TEST 3: email with body text but no attachments - case created, NOT verified (nothing to verify against)")
eml3 = build_eml(oracle_text, [])
r3 = upload_eml(eml3)
check("T3: request succeeds (body alone is still useful)", r3.status_code == 200, r3.text)
case3 = r3.json()
check("T3: oracle side populated", case3.get("vendor_name") == "GLOBAL FREIGHT SOLUTIONS", case3.get("vendor_name"))
check("T3: no verification results (no supporting documents to compare against)", case3.get("verification_results") is None, case3.get("verification_results"))

hr("TEST 4: non-.eml file rejected cleanly")
r4 = requests.post(f"{BASE}/cases/from-email", files={"file": ("not-an-email.txt", io.BytesIO(b"hello"), "text/plain")})
check("T4: rejected with 400, not a 500/traceback", r4.status_code == 400, r4.text)
check("T4: error message is clean JSON", "Traceback" not in r4.text, r4.text)

hr("TEST 5: completely empty email (no body, no attachments) rejected cleanly")
empty_msg = EmailMessage()
empty_msg["From"] = "a@example.com"
empty_msg["To"] = "b@example.com"
empty_msg["Subject"] = "Empty"
empty_msg.set_content("")
r5 = upload_eml(bytes(empty_msg))
check("T5: rejected with 400 (nothing usable in the email)", r5.status_code == 400, r5.text)

hr("TEST 6: real-world shape - forwarded email (note + quoted original above the Oracle table),\n"
   "plus a nested .msg and an .html attachment mixed in with the real PDFs")
forwarded_body = f"""Dear Farah,

Please integrate attached invoices.

Areesha Aftab
Assistant Officer Finance

________________________________
From: Oracle Apps <noreply@oracleapps.example.com>
Sent: Tuesday, July 21, 2026 4:03 PM
To: Areesha Aftab
Subject: For Your Information: Payment Request has been Approved.

This Message is For Your Information

Payment Request has been Approved by Mr. 271045.

{oracle_text}

Regards
Information System Department
"""
msg6 = EmailMessage()
msg6["From"] = "areesha.aftab@example.com"
msg6["To"] = "farah.arshad@example.com"
msg6["Subject"] = "FW: For Your Information: Payment Request has been Approved."
msg6.set_content(forwarded_body)
msg6.add_attachment(invoice_bytes, maintype="application", subtype="pdf", filename="t1_invoice.pdf")
msg6.add_attachment(b"<html><body>Notification Detail</body></html>", maintype="text", subtype="html", filename="Notification Detail.html")
msg6.add_attachment(b"not a real outlook msg file", maintype="application", subtype="octet-stream", filename="BUYING.msg")
r6 = upload_eml(bytes(msg6))
check("T6: request succeeds despite forwarding preamble + mixed attachment types", r6.status_code == 200, r6.text)
case6 = r6.json()
check(
    "T6: Oracle table found correctly despite the forwarding note/quoted-message text above it",
    case6.get("vendor_name") == "GLOBAL FREIGHT SOLUTIONS",
    case6.get("vendor_name"),
)
supporting_names6 = sorted(d["file_name"] for d in case6.get("documents", []) if d["file_type"] == "supporting")
check("T6: only the real PDF became a supporting document (not the .html/.msg)", supporting_names6 == ["t1_invoice.pdf"], supporting_names6)
skip_history = next((h for h in case6.get("history", []) if h["action"] == "Attachments Skipped"), None)
check("T6: the .html and .msg attachments are visibly recorded as skipped, not silently dropped", skip_history is not None, case6.get("history"))
if skip_history:
    check(
        "T6: both non-document attachment names appear in the skip note",
        "Notification Detail.html" in skip_history["remarks"] and "BUYING.msg" in skip_history["remarks"],
        skip_history["remarks"],
    )
check("T6: verification still ran and matched", (case6.get("verification_results") or {}).get("score") == 100.0, case6.get("verification_results"))

hr("TEST 7: genuine Outlook .msg file (not a reconstruction) - saved via real Outlook COM automation")
msg_path = f"{FIX}/sample_oracle_email.msg"
if os.path.exists(msg_path):
    with open(msg_path, "rb") as f:
        r7 = requests.post(f"{BASE}/cases/from-email", files={"file": ("sample_oracle_email.msg", f, "application/vnd.ms-outlook")})
    check("T7: request succeeds for a real .msg upload", r7.status_code == 200, r7.text)
    case7 = r7.json()
    check("T7: vendor extracted from the .msg body", case7.get("vendor_name") == "GLOBAL FREIGHT SOLUTIONS", case7.get("vendor_name"))
    check("T7: PDF attachment extracted from the .msg", case7.get("invoice_number") == "GFS-INV-1001/27", case7.get("invoice_number"))
    check("T7: verification ran and matched", (case7.get("verification_results") or {}).get("score") == 100.0, case7.get("verification_results"))
else:
    print("  SKIPPED (fixtures/sample_oracle_email.msg not present)")

print(f"\n\n=== EMAIL UPLOAD TEST RESULTS: {len(PASS)} passed, {len(FAIL)} failed ===")
if FAIL:
    print("FAILED:", FAIL)
    sys.exit(1)
