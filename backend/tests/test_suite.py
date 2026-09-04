"""Scenario regression suite (35 tests): perfect match, mismatch, missing,
multi-document evidence, conflicts, OCR, case isolation, approval gating,
re-verification reset. Requires the backend running at http://127.0.0.1:8000
and the fixtures generated (see generate_fixtures.py).
"""
import os
import sys

import requests

BASE = "http://127.0.0.1:8000"
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(TESTS_DIR, "fixtures")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name, "" if cond else detail)


def _login_or_signup(email, password, name):
    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password})
    if r.status_code == 200:
        return r.json()["token"]
    r = requests.post(f"{BASE}/auth/signup", json={"name": name, "email": email, "password": password})
    r.raise_for_status()
    return r.json()["token"]


AUTH_TOKEN = _login_or_signup("test.suite@financeai.test", "TestSuitePass123", "Test Suite Runner")
AUTH_HEADERS = {"Authorization": f"Bearer {AUTH_TOKEN}"}


def new_case():
    r = requests.post(f"{BASE}/cases", json={"notes": "automated test"})
    r.raise_for_status()
    return r.json()["id"]


def upload_oracle(case_id, path):
    with open(path, "rb") as f:
        return requests.post(f"{BASE}/cases/{case_id}/oracle-document", files={"file": (os.path.basename(path), f, "application/pdf")})


def upload_supporting(case_id, paths):
    handles = [open(p, "rb") for p in paths]
    files = [("files", (os.path.basename(p), h, "application/pdf")) for p, h in zip(paths, handles)]
    r = requests.post(f"{BASE}/cases/{case_id}/supporting-documents", files=files)
    for h in handles:
        h.close()
    return r


def verify(case_id):
    return requests.post(f"{BASE}/cases/{case_id}/verify")


def field(vr, name):
    return next((i for i in vr["items"] if i["field"] == name), None)


def run():
    print("\nTEST 1: perfect matching documents")
    c = new_case()
    upload_oracle(c, f"{FIX}/t1_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t1_invoice.pdf"])
    r = verify(c)
    case = r.json()
    vr = case["verification_results"]
    check("T1 all applicable fields matched", vr["mismatched"] == 0 and vr["missing"] == 0, vr)
    check("T1 score is 100", vr["score"] == 100.0, vr["score"])
    fr = requests.post(f"{BASE}/cases/{c}/finance/approve", json={"remarks": "ok"}, headers=AUTH_HEADERS)
    check("T1 finance approval allowed", fr.status_code == 200, fr.text)

    print("\nTEST 2: vendor mismatch only")
    c = new_case()
    upload_oracle(c, f"{FIX}/t2_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t2_invoice.pdf"])
    case = verify(c).json()
    vr = case["verification_results"]
    v = field(vr, "Vendor Name")
    check("T2 vendor is MISMATCH", v["status"] == "MISMATCH", v)
    others_ok = all(i["status"] in ("MATCHED", "N/A") for i in vr["items"] if i["field"] != "Vendor Name")
    check("T2 other fields still matched", others_ok, vr["items"])
    fr_noremarks = requests.post(f"{BASE}/cases/{c}/finance/approve", json={"remarks": ""}, headers=AUTH_HEADERS)
    check("T2 finance approval requires remarks when there's a mismatch", fr_noremarks.status_code == 400, fr_noremarks.text)
    fr = requests.post(f"{BASE}/cases/{c}/finance/approve", json={"remarks": "Vendor name mismatch acknowledged, forwarding to audit"}, headers=AUTH_HEADERS)
    check("T2 finance approval succeeds with remarks despite mismatch", fr.status_code == 200, fr.text)
    check("T2 finance status is Approved despite exception", fr.json()["finance_status"] == "Approved", fr.json())
    ar = requests.post(f"{BASE}/cases/{c}/audit/approve", json={"remarks": "Reviewed and accepted"}, headers=AUTH_HEADERS)
    check("T2 audit can approve after finance forwards with exceptions", ar.status_code == 200, ar.text)

    print("\nTEST: registered vendor alias resolves what would otherwise be a mismatch")
    alias_resp = requests.post(
        f"{BASE}/settings/vendor-aliases",
        json={"alias_name": "DIFFERENT VENDOR NAME LTD", "canonical_name": "GLOBAL FREIGHT SOLUTIONS"},
        headers=AUTH_HEADERS,
    )
    check("Vendor alias: created successfully", alias_resp.status_code == 200, alias_resp.text)
    alias_id = alias_resp.json().get("id")
    try:
        list_resp = requests.get(f"{BASE}/settings/vendor-aliases", headers=AUTH_HEADERS)
        check("Vendor alias: appears in the list", any(a["id"] == alias_id for a in list_resp.json()), list_resp.text)

        c = new_case()
        upload_oracle(c, f"{FIX}/t2_oracle.pdf")
        upload_supporting(c, [f"{FIX}/t2_invoice.pdf"])
        vr = verify(c).json()["verification_results"]
        v = field(vr, "Vendor Name")
        check("Vendor alias: MATCHED instead of MISMATCH once registered", v["status"] == "MATCHED", v)
    finally:
        if alias_id is not None:
            del_resp = requests.delete(f"{BASE}/settings/vendor-aliases/{alias_id}", headers=AUTH_HEADERS)
            check("Vendor alias: deleted cleanly", del_resp.status_code == 200, del_resp.text)

    print("\nTEST: an UNREGISTERED vendor name difference still MISMATCHes (no alias applied)")
    c = new_case()
    upload_oracle(c, f"{FIX}/t2_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t2_invoice.pdf"])
    vr = verify(c).json()["verification_results"]
    v = field(vr, "Vendor Name")
    check("Vendor alias: MISMATCH again after the alias was removed", v["status"] == "MISMATCH", v)

    print("\nTEST 3: invoice number mismatch")
    c = new_case()
    upload_oracle(c, f"{FIX}/t3_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t3_invoice.pdf"])
    vr = verify(c).json()["verification_results"]
    v = field(vr, "Invoice Number")
    check("T3 invoice number is MISMATCH", v["status"] == "MISMATCH", v)

    print("\nTEST 4: amount mismatch")
    c = new_case()
    upload_oracle(c, f"{FIX}/t4_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t4_invoice.pdf"])
    vr = verify(c).json()["verification_results"]
    v = field(vr, "Invoice Amount")
    check("T4 amount is MISMATCH", v["status"] == "MISMATCH", v)

    print("\nTEST 5: invoice number missing everywhere")
    c = new_case()
    upload_oracle(c, f"{FIX}/t5_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t5_invoice.pdf"])
    vr = verify(c).json()["verification_results"]
    v = field(vr, "Invoice Number")
    check("T5 invoice number is MISSING", v["status"] == "MISSING", v)

    print("\nTEST 6: invoice number only in 2nd supporting doc")
    c = new_case()
    upload_oracle(c, f"{FIX}/t6_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t6_doc1.pdf", f"{FIX}/t6_doc2.pdf"])
    vr = verify(c).json()["verification_results"]
    v = field(vr, "Invoice Number")
    check("T6 invoice number is MATCHED (not Missing)", v["status"] == "MATCHED", v)
    check("T6 source is doc2", v["source_document"] == "t6_doc2.pdf", v)

    print("\nTEST 7: scanned PDF triggers OCR automatically")
    c = new_case()
    upload_oracle(c, f"{FIX}/t1_oracle.pdf")
    r2 = upload_supporting(c, [f"{FIX}/t7_scanned_invoice.pdf"])
    check("T7 scanned upload succeeds (no 'no selectable text' failure)", r2.status_code == 200, r2.text)
    if r2.status_code == 200:
        doc = next(d for d in r2.json()["documents"] if d["file_type"] == "supporting")
        check("T7 used_ocr flag set", doc["used_ocr"] is True, doc)
        check("T7 OCR actually extracted the invoice number", doc["extracted_data"].get("invoice_number") == "GFS-INV-1001/27", doc["extracted_data"])

    print("\nTEST: formatting-difference values still match")
    c = new_case()
    upload_oracle(c, f"{FIX}/t1_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t_format_invoice.pdf"])
    vr = verify(c).json()["verification_results"]
    check("Formatting: vendor case-insensitive match", field(vr, "Vendor Name")["status"] == "MATCHED", field(vr, "Vendor Name"))
    check("Formatting: date format match", field(vr, "Invoice Date")["status"] == "MATCHED", field(vr, "Invoice Date"))
    check("Formatting: amount without comma/decimals match", field(vr, "Invoice Amount")["status"] == "MATCHED", field(vr, "Invoice Amount"))

    print("\nTEST: a matching value wins even if another document disagrees")
    c = new_case()
    upload_oracle(c, f"{FIX}/t_conflict_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t_conflict_doc1.pdf", f"{FIX}/t_conflict_doc2.pdf"])
    vr = verify(c).json()["verification_results"]
    v = field(vr, "HAWB / HBL")
    check("Match wins: MATCHED despite a differing value in another document", v["status"] == "MATCHED", v)
    check("Match wins: sourced to the document with the correct value", v["source_document"] == "t_conflict_doc1.pdf", v)
    check("Match wins: both candidate values still visible as evidence", {c["value"] for c in v["candidates"]} == {"HAWB100200", "HAWB999999"}, v["candidates"])

    print("\nTEST: genuine conflict (Oracle's value matches NEITHER supporting document)")
    c = new_case()
    upload_oracle(c, f"{FIX}/t_conflict2_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t_conflict2_doc1.pdf", f"{FIX}/t_conflict2_doc2.pdf"])
    vr = verify(c).json()["verification_results"]
    v = field(vr, "HAWB / HBL")
    check("Genuine conflict: surfaced as NEEDS_REVIEW, not silently matched", v["status"] == "NEEDS_REVIEW", v)
    check("Genuine conflict: disagreement between supporting docs is flagged", v["conflicting_sources"] is True, v)
    check("Genuine conflict: both candidate values are visible as evidence", {c["value"] for c in v["candidates"]} == {"HAWB111111", "HAWB222222"}, v["candidates"])

    print("\nTEST 9: case isolation (Case B must contain nothing from Case A)")
    case_a = new_case()
    upload_oracle(case_a, f"{FIX}/t1_oracle.pdf")
    upload_supporting(case_a, [f"{FIX}/t1_invoice.pdf"])
    verify(case_a)
    fr = requests.post(f"{BASE}/cases/{case_a}/finance/approve", json={"remarks": "ok"}, headers=AUTH_HEADERS)
    check("T9 setup: case A finance approval succeeds", fr.status_code == 200, fr.text)
    ar = requests.post(f"{BASE}/cases/{case_a}/audit/approve", json={"remarks": "ok"}, headers=AUTH_HEADERS)
    check("T9 setup: case A audit approval succeeds", ar.status_code == 200, ar.text)

    case_b = new_case()
    b = requests.get(f"{BASE}/cases/{case_b}").json()
    check("T9 case B has zero documents", len(b["documents"]) == 0, b["documents"])
    check("T9 case B has no verification results", b["verification_results"] is None, b["verification_results"])
    check("T9 case B finance pending", b["finance_status"] == "Pending", b["finance_status"])
    check("T9 case B audit pending", b["audit_status"] == "Pending", b["audit_status"])
    check("T9 case B vendor name is empty", b["vendor_name"] is None, b["vendor_name"])
    check("T9 case A unaffected by case B creation", requests.get(f"{BASE}/cases/{case_a}").json()["finance_status"] == "Approved")

    print("\nTEST 12: audit before finance is blocked")
    c = new_case()
    upload_oracle(c, f"{FIX}/t1_oracle.pdf")
    upload_supporting(c, [f"{FIX}/t1_invoice.pdf"])
    verify(c)
    ar = requests.post(f"{BASE}/cases/{c}/audit/approve", json={"remarks": "x"}, headers=AUTH_HEADERS)
    check("T12 audit blocked before finance", ar.status_code == 400, ar.text)

    print("\nTEST 13: audit after finance is allowed")
    requests.post(f"{BASE}/cases/{c}/finance/approve", json={"remarks": "ok"}, headers=AUTH_HEADERS)
    ar = requests.post(f"{BASE}/cases/{c}/audit/approve", json={"remarks": "ok"}, headers=AUTH_HEADERS)
    check("T13 audit allowed after finance", ar.status_code == 200, ar.text)

    print("\nTEST 14: replacing a document resets verification and approvals")
    check("T14 pre-condition: case is Audit Approved", requests.get(f"{BASE}/cases/{c}").json()["audit_status"] == "Approved")
    upload_supporting(c, [f"{FIX}/t2_invoice.pdf"])
    after = requests.get(f"{BASE}/cases/{c}").json()
    check("T14 verification reset", after["verification_results"] is None, after["verification_results"])
    check("T14 finance status reset to Pending", after["finance_status"] == "Pending", after["finance_status"])
    check("T14 audit status reset to Pending", after["audit_status"] == "Pending", after["audit_status"])
    history_actions = [h["action"] for h in after["history"]]
    check("T14 history records the reset", "Case Reset" in history_actions, history_actions)

    print(f"\n\n=== RESULTS: {len(PASS)} passed, {len(FAIL)} failed ===")
    if FAIL:
        print("FAILED:", FAIL)
        sys.exit(1)


if __name__ == "__main__":
    run()
