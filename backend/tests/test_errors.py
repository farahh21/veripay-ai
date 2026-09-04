"""Error-handling suite (8 tests): unknown case 404s, non-PDF/corrupted
uploads, verify-without-documents - all must return clean JSON, never a raw
Python traceback. Requires the backend running at http://127.0.0.1:8000.
"""
import requests

BASE = "http://127.0.0.1:8000"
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


AUTH_TOKEN = _login_or_signup("test.errors@financeai.test", "TestErrorsPass123", "Test Errors Runner")
AUTH_HEADERS = {"Authorization": f"Bearer {AUTH_TOKEN}"}


r = requests.get(f"{BASE}/cases/CASE-DOES-NOT-EXIST")
check("404 for unknown case", r.status_code == 404, r.text)
check("404 body is clean JSON (no traceback)", "Traceback" not in r.text and "detail" in r.json(), r.text)

c = requests.post(f"{BASE}/cases", json={}).json()["id"]
r = requests.post(f"{BASE}/cases/{c}/oracle-document", files={"file": ("not_a_pdf.txt", b"hello world", "text/plain")})
check("non-PDF upload rejected with 400", r.status_code == 400, r.text)
check("non-PDF error message is friendly", "Traceback" not in r.text, r.text)

c2 = requests.post(f"{BASE}/cases", json={}).json()["id"]
r = requests.post(f"{BASE}/cases/{c2}/verify")
check("verify blocked with no Oracle doc", r.status_code == 400, r.text)

r = requests.post(f"{BASE}/cases/{c2}/oracle-document", files={"file": ("garbage.pdf", b"this is not a real pdf file at all", "application/pdf")})
check("corrupted PDF rejected cleanly (not 500 w/ traceback)", r.status_code in (400, 422), r.text)
check("corrupted PDF error has no traceback", "Traceback" not in r.text, r.text)

r = requests.post(f"{BASE}/cases/CASE-NOPE/finance/approve", json={"remarks": "x"})
check("finance approve on unknown case blocked (auth required first)", r.status_code == 401, r.text)

r = requests.post(f"{BASE}/cases/CASE-NOPE/finance/approve", json={"remarks": "x"}, headers=AUTH_HEADERS)
check("finance approve on unknown case -> 404 (once authenticated)", r.status_code == 404, r.text)

r = requests.post(f"{BASE}/settings/vendor-aliases", json={"alias_name": "Duplicate Test Vendor Co", "canonical_name": "Vendor A"}, headers=AUTH_HEADERS)
check("first vendor alias registration succeeds", r.status_code == 200, r.text)
r2 = requests.post(f"{BASE}/settings/vendor-aliases", json={"alias_name": "duplicate test vendor co", "canonical_name": "Vendor B"}, headers=AUTH_HEADERS)
check("registering the SAME alias_name again (case-insensitive) with a DIFFERENT canonical is rejected, not silently allowed to conflict", r2.status_code == 400, r2.text)
check("the rejection explains which existing rule is in the way", "Vendor A" in r2.text, r2.text)

print(f"\n=== ERROR-HANDLING RESULTS: {len(PASS)} passed, {len(FAIL)} failed ===")
if FAIL:
    print("FAILED:", FAIL)
