"""Shared text-cleaning, label-matching and document-type helpers.

Centralizes logic that used to be duplicated (and drifting) between the
Oracle parser and the supporting-document parser: what counts as a
"garbage" value (a label that leaked through as if it were a value),
numeric-amount parsing, and content-based (never filename-based)
document-type detection.
"""
import re
from typing import Dict, List, Optional, Tuple

from rapidfuzz import fuzz

# ---------------------------------------------------------------------------
# Canonical field labels. Used two ways:
#  1. To fuzzy-match a table/column HEADER to a canonical field name.
#  2. To reject a captured VALUE that is actually just a label (structural
#     check instead of a hand-maintained flat blacklist).
# ---------------------------------------------------------------------------
FIELD_LABEL_ALIASES: Dict[str, List[str]] = {
    "vendor_name": ["vendor name", "vendor", "supplier name", "supplier", "payee name", "payee", "beneficiary"],
    "branch": ["branch"],
    "location": ["location"],
    "branch_location": ["branch location"],
    "invoice_number": ["invoice no", "invoice number", "invoice#", "inv no", "inv#"],
    "invoice_date": ["invoice date", "date of issue"],
    "due_date": ["due date"],
    "invoice_amount": ["amount", "invoice amount", "payment amount", "total amount", "amount due", "total payable", "gross amount"],
    "currency": ["currency"],
    "exchange_rate": ["exchange rate", "ex rate", "fx rate", "tt selling"],
    "mawb_mbl": ["mawb/mbl_num", "mawb/mbl", "mawb", "mbl", "mbl no", "mawb no", "master bill of lading", "master airway bill"],
    "hawb_hbl": ["hawb/hbl_num", "hawb/hbl", "hawb", "hbl", "hbl no", "hawb no", "house bill of lading", "house airway bill", "bill of lading"],
    "job_number": ["job number", "job no"],
    "request_no": ["request no", "request number", "sr no"],
    "payment_type": ["payment type"],
    "mode_of_payment": ["mode of payment"],
}

# Flat set of every label phrase, normalized, used for the garbage-value guard.
_ALL_LABEL_TOKENS = {
    re.sub(r"[^a-z0-9]", "", alias)
    for aliases in FIELD_LABEL_ALIASES.values()
    for alias in aliases
}
_GENERIC_INVALID = {
    "", "na", "n/a", "n\\a", "none", "null", "notrequired", "notdetected", "notfound", "-", "details",
    "paymentrequestdetails", "sr", "no",
    # Bare single field-label words - FIELD_LABEL_ALIASES only has compound
    # phrases ("invoice date", "due date"), so a lone "Date" or "Amount"
    # captured as a VALUE (a neighboring column header bleeding in) isn't
    # caught by the alias-token check above. A real branch/location/ID is
    # never literally the word "Date" on its own.
    "date", "amount", "currency", "rate", "number", "invoice", "due",
    "exchange", "vendor", "branch", "location", "job", "request", "total",
    "mode", "payment", "type",
}


def match_header(cell_text: Optional[str], threshold: int = 80) -> Optional[str]:
    """Fuzzy-match a table header cell to a canonical field key.

    Returns the canonical key (e.g. "vendor_name") or None if nothing scores
    above the threshold. Used only to identify which COLUMN a header names —
    never to decide whether two extracted VALUES are equal.
    """
    if not cell_text:
        return None
    normalized = re.sub(r"\s+", " ", cell_text).strip().lower()
    if not normalized:
        return None
    # A real column header commonly tacks a currency indicator onto the
    # field name itself ("AMOUNT RS.", "AMOUNT (PKR)", "CHARGES IN USD")
    # - diluting the fuzzy-match ratio against a short alias like "amount"
    # just enough to fall under threshold (a real case: "amount rs." only
    # scored 75 against "amount", never actually recognized as
    # invoice_amount at all). Stripped before matching, not after, so
    # every alias benefits, not just invoice_amount.
    normalized = re.sub(
        r"\s*\(?\s*(?:in\s+)?(?:rs\.?|pkr|usd|eur|gbp|aed|cny|rmb|jpy|sar|cad|chf)\s*\)?\s*$",
        "", normalized,
    ).strip() or normalized

    best_key: Optional[str] = None
    best_score = 0.0
    for key, aliases in FIELD_LABEL_ALIASES.items():
        for alias in aliases:
            score = fuzz.ratio(normalized, alias)
            if score > best_score:
                best_score = score
                best_key = key
    if best_score >= threshold:
        # A bare "INVOICE" (a document's own title heading, extremely
        # common) fuzzy-matches "invoice#"/"invoice no" on character
        # overlap alone even though it has no number/no/# indicator - a
        # real invoice-NUMBER column header always includes one.
        if best_key == "invoice_number" and re.sub(r"[^a-z0-9]", "", normalized) == "invoice":
            return None
        return best_key
    return None


MAX_PLAUSIBLE_VALUE_LENGTH = 80


def is_garbage_value(val: Optional[str]) -> bool:
    """True if `val` looks like a stray label/header/OCR-noise run rather
    than a real, single field value."""
    if not val:
        return True
    cleaned = val.strip().lower()
    cleaned_alnum = re.sub(r"[^a-z0-9]", "", cleaned)

    if cleaned_alnum in _GENERIC_INVALID or cleaned_alnum in _ALL_LABEL_TOKENS:
        return True

    # A single field value is never a whole sentence/paragraph. This also
    # catches runaway greedy regex matches against noisy OCR text, which
    # otherwise happily capture hundreds of characters of unrelated content.
    if len(val.strip()) > MAX_PLAUSIBLE_VALUE_LENGTH:
        return True
    if val.strip().count(" ") >= 8:
        return True

    # A value that is itself several concatenated header words in a row
    # (e.g. a mis-joined header line captured as a "value").
    header_words = ["vendor", "branch", "location", "invoice", "date", "amount", "currency", "exchange", "mawb", "hawb", "job", "request"]
    keyword_count = sum(1 for kw in header_words if kw in cleaned)
    if keyword_count >= 3:
        return True

    # Single stray character/punctuation.
    if len(re.sub(r"\s+", "", val)) <= 1 and val.strip().upper() not in ["1", "0"]:
        return True

    return False


def clean_str(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    cleaned = re.sub(r"\s+", " ", str(val)).strip()
    # A real extracted value never legitimately starts with a stray
    # colon/dash - it's leftover from a label-adjacent capture reading
    # across a line break (e.g. "Invoice No :\nGTAED26080027" -> ":
    # GTAED26080027"). Stripping it here, at the source, means the UI
    # never displays it and every downstream comparison sees the same
    # clean value regardless of which extraction path produced it.
    cleaned = re.sub(r"^[:\-]+\s*", "", cleaned)
    if is_garbage_value(cleaned):
        return None
    return cleaned


def parse_numeric_amount(val: Optional[str]) -> Optional[float]:
    if not val:
        return None
    text = str(val).strip()

    # A PDF's own kerning/spacing can split ONE number into two runs with
    # a stray space between them ("4 6,927" instead of "46,927" - a real
    # case, a grand total's leading digit rendered with a wider gap than
    # the rest). Only collapsed when the run BEFORE the space is a single
    # LONE digit (not part of a longer run - a real multi-digit number
    # like "37,935 8,992", two genuinely separate comma-grouped amounts on
    # one flattened line, must never be merged into one) and what follows
    # is already a validly comma-grouped number of its own.
    text = re.sub(r"(?<!\d)(\d)\s+(?=\d{1,3}(?:,\d{3})+\b)", r"\1", text)

    # Isolate the numeric run first, dropping a trailing/leading currency
    # code or symbol ("434,30 EUR") - the European-format check below is
    # anchored to the FULL string, so without this it silently fails on
    # any value that isn't bare digits/punctuation, falling through to
    # the thousands-separator branch and turning "434,30" into 43430
    # instead of 434.30.
    num_match = re.search(r"[0-9][0-9,\.]*", text)
    numeric_text = num_match.group(0) if num_match else text
    cleaned = numeric_text.replace(" ", "").replace(",", "")

    # European format: 1.202,00 -> 1202.00 / 434,30 -> 434.30
    if re.match(r"^\d{1,3}(?:\.\d{3})*,\d{2}$", numeric_text):
        cleaned = numeric_text.replace(".", "").replace(",", ".")

    match = re.search(r"(\d+(?:\.\d+)?)", cleaned)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Content-based document type detection (never based on filename).
# ---------------------------------------------------------------------------
DOCUMENT_TYPE_KEYWORDS: Dict[str, List[str]] = {
    "invoice": ["tax invoice", "commercial invoice", "invoice"],
    "debit_note": ["debit note"],
    "credit_note": ["credit note"],
    "house_bill_of_lading": ["house bill of lading", "house b/l", "hbl"],
    "master_bill_of_lading": ["master bill of lading", "master b/l", "mbl"],
    "house_airway_bill": ["house air waybill", "house airway bill", "hawb"],
    "master_airway_bill": ["master air waybill", "master airway bill", "mawb"],
    "packing_list": ["packing list"],
    "delivery_order": ["delivery order"],
    "bank_advice": ["bank advice", "swift message", "remittance advice"],
    "exchange_rate_sheet": [
        "exchange rate", "tt selling rate", "rate sheet", "rates sheet", "fx rates sheet",
        "fx rate sheet", "tt selling", "tt buying", "treasury sales desk", "forex rate",
    ],
    "oracle_payment_request": ["payment request details"],
}


def detect_document_type(text: str) -> str:
    if not text:
        return "unknown"
    lowered = text.lower()
    best_type = "unknown"
    best_score = 0
    for doc_type, keywords in DOCUMENT_TYPE_KEYWORDS.items():
        score = sum(lowered.count(kw) for kw in keywords)
        if score > best_score:
            best_score = score
            best_type = doc_type
    return best_type


def combine_branch_location(branch: Optional[str], location: Optional[str]) -> Optional[str]:
    branch = clean_str(branch)
    location = clean_str(location)
    if branch and location and branch.lower() != location.lower():
        return f"{branch} ({location})"
    return branch or location
