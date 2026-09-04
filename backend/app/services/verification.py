import re
from decimal import Decimal, InvalidOperation
from typing import List, Dict, Optional, Any, Tuple
from app.schemas.payment import EvidenceCandidate, ExtractedFields, VerificationItem, VerificationSummary
from app.services.buying_rate import verify_buying_rate


MONTH_MAP = {
    "jan": "01", "january": "01",
    "feb": "02", "february": "02",
    "mar": "03", "march": "03",
    "apr": "04", "april": "04",
    "may": "05",
    "jun": "06", "june": "06",
    "jul": "07", "july": "07",
    "aug": "08", "august": "08",
    "sep": "09", "september": "09",
    "oct": "10", "october": "10",
    "nov": "11", "november": "11",
    "dec": "12", "december": "12",
}
_MONTH_ALT = "|".join(MONTH_MAP.keys())

# Canonical currency mapping - collapses symbols, abbreviations and common
# names ("Rs", "Rs.", "₨", "Pakistani Rupee") onto ISO-style codes so
# "PKR 36,000" and "Rs. 36,000" are recognized as the same currency.
CURRENCY_ALIASES = {
    "pkr": "PKR", "rs": "PKR", "rs.": "PKR", "₨": "PKR", "pakistani rupee": "PKR", "pak rupee": "PKR", "pak rs": "PKR",
    "usd": "USD", "$": "USD", "us$": "USD", "us dollar": "USD", "us dollars": "USD", "dollar": "USD",
    "eur": "EUR", "€": "EUR", "euro": "EUR", "euros": "EUR",
    "gbp": "GBP", "£": "GBP", "british pound": "GBP", "pound sterling": "GBP", "pound": "GBP",
    "aed": "AED", "dirham": "AED",
    "cny": "CNY", "rmb": "CNY", "¥": "CNY", "chinese yuan": "CNY", "yuan": "CNY",
    "jpy": "JPY", "japanese yen": "JPY", "yen": "JPY",
    "sar": "SAR", "saudi riyal": "SAR", "riyal": "SAR",
    "cad": "CAD", "chf": "CHF",
}
_CURRENCY_TOKEN_RE = re.compile(
    r"(PKR|USD|EUR|GBP|AED|CNY|RMB|JPY|SAR|CAD|CHF|Rs\.?|₨|\$|€|£|¥)",
    re.I,
)


def is_empty_or_na(val: Optional[Any]) -> bool:
    if val is None:
        return True
    s = str(val).strip().lower()
    # "n-a" (hyphen instead of slash) is a real Oracle export variant -
    # a real case had "MAWB_MBL_NUM ... N-A" in the row itself, which
    # wasn't recognized as "not applicable" and instead compared as if
    # it were a real (but non-matching) MAWB value.
    return s in ["", "n/a", "na", "n\\a", "n-a", "-", "none", "null", "not detected", "not required"]


def normalize_text(val: Optional[str]) -> str:
    if not val:
        return ""
    v = re.sub(r"\s+", " ", str(val)).strip().lower()
    return v


def normalize_vendor(val: Optional[str]) -> str:
    """
    Normalizes vendor names for comparison without over-normalizing.
    e.g. 'SEA HAWK SHIPPING LINE' != 'SEA HAWK SHIPPING LINE PAKISTAN'
    """
    if not val:
        return ""
    v = str(val).strip().lower()
    v = v.replace("&", "and")
    # Periods are deleted outright, not turned into spaces: abbreviation
    # dots have no surrounding whitespace ("B.V." -> "bv", "N.V." -> "nv",
    # "S.A." -> "sa"), while sentence-style periods are already followed by
    # a space ("Corp. International" -> "Corp International" either way).
    # Replacing with a space instead would wrongly split "B.V." into two
    # separate tokens "b v" that no longer match the unpunctuated "BV" an
    # Oracle export typically uses for the same company.
    v = v.replace(".", "")
    v = re.sub(r"[,/\\_()-]", " ", v)
    # "Pvt Ltd" / "(Private) Ltd" / "(Pvt.) Limited" are all the exact same
    # legal form (near-universal on Pakistani/Indian company registrations)
    # - a real case had Oracle's own "PVT LTD" abbreviation fail to match
    # the same vendor's invoice spelling it out as "(Private) Ltd".
    v = re.sub(r"\bpvt\b", "private", v)
    # "Co Ltd" / "Company Limited" are the same legal-entity abbreviation
    # pair too (near-universal on Bangladeshi/other Commonwealth company
    # registrations) - a real case had Oracle's own "... COMPANY LIMITED"
    # fail to match the same vendor's invoice abbreviating it as "... CO
    # LTD" in its own beneficiary/bank-transfer details.
    v = re.sub(r"\bco\b", "company", v)
    v = re.sub(r"\bltd\b", "limited", v)
    v = re.sub(r"\s+", " ", v).strip()
    return v


def normalize_invoice_id(val: Optional[str]) -> str:
    """Identifier comparison ignores harmless formatting only: case,
    whitespace (including around separators like '/'), and stray commas/
    periods. 'SHS-JI-967/27' and 'SHS-JI-967 / 27' are the same identifier;
    'SHS-JI-967/27' and 'SHS-JI-968/27' remain different. A leading colon
    (a label-adjacent value capture can leave one behind - "Invoice No :
    GTAED26080027" read across a line break as ": GTAED26080027") is
    stripped too: a real identifier never starts with one, so two
    documents that agree except for this ARE the same value, not a
    conflict. A trailing/embedded '*' is stripped the same way - it's a
    footnote marker some source systems attach to a value, never a
    genuine part of the identifier itself."""
    if not val:
        return ""
    v = str(val).strip().upper()
    v = re.sub(r"^[:\-\s]+", "", v)
    v = re.sub(r"\s+", "", v)
    v = re.sub(r"[.,*]", "", v)
    return v


_ID_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/]{3,39}")


def value_found_in_raw_text(oracle_norm: str, raw_text: Optional[str], normalizer) -> bool:
    """Scans raw_text for any standalone ID-shaped token that normalizes
    to EXACTLY Oracle's value - used as a fallback when no label-based
    extraction found the field at all, for real documents that print the
    MAWB/HAWB/invoice/job number under a label wording nobody's taught
    the system yet. This is NOT a substring/concatenation search over the
    whole flattened text (which could stitch together fragments of two
    unrelated numbers) - it only ever compares whole, already
    whitespace/punctuation-bounded tokens, one at a time, for an EXACT
    match after the same normalization used everywhere else. Safe
    specifically because these IDs are high-entropy: an unrelated token
    coincidentally normalizing to the exact same string is vanishingly
    unlikely once it's a few characters long."""
    if not raw_text or not oracle_norm or len(oracle_norm) < 4:
        return False
    for m in _ID_TOKEN_RE.finditer(raw_text):
        if normalizer(m.group(0)) == oracle_norm:
            return True
    return False


_AWB_NUMBER_RE = re.compile(r"\b(\d{3})[\s\-]{1,3}(\d{8})\b")


def _awb_check_digit_valid(serial: str) -> bool:
    """IATA Resolution 600a: an air waybill serial number's last digit is
    the first 7 digits mod 7 - a real, globally standardized check, not a
    guess. Used to avoid treating an unrelated 11-digit number (an amount,
    a phone number) as a candidate MAWB match."""
    try:
        return int(serial[:7]) % 7 == int(serial[7])
    except (ValueError, IndexError):
        return False


def awb_number_found_in_raw_text(oracle_norm: str, raw_text: Optional[str]) -> bool:
    """MAWB numbers follow IATA's universal 3-digit-airline-prefix +
    8-digit-serial shape, and on real AWB forms are often stamped at the
    top/bottom of the page with NO label at all, sometimes with other
    printed text (an airport code, etc.) breaking up the prefix and serial
    elsewhere on the same form - but the same document usually also prints
    a second, clean, unbroken occurrence (a barcode caption, a footer
    stamp). This scans for that shape directly (prefix and serial
    separated by up to a few spaces/hyphens - "176 - 64706530" is a real
    example, printed with a space-hyphen-space between prefix and serial -
    validated with the real IATA check digit) rather than requiring a
    label match. HAWB/invoice/job
    numbers don't have a standardized shape like this, so this is only
    ever used for mawb_mbl."""
    if not raw_text or not oracle_norm:
        return False
    for m in _AWB_NUMBER_RE.finditer(raw_text):
        prefix, serial = m.group(1), m.group(2)
        if not _awb_check_digit_valid(serial):
            continue
        if f"{prefix}{serial}" == oracle_norm:
            return True
    return False


def normalize_id(val: Optional[str]) -> str:
    if not val:
        return ""
    v = str(val).strip().upper()
    v = re.sub(r"^:+", "", v)  # stray leading colon from a label-adjacent capture
    v = re.sub(r"[\s\-_]", "", v)
    return v


def normalize_currency(val: Optional[Any]) -> Optional[str]:
    if val is None or is_empty_or_na(val):
        return None
    s = str(val).strip().lower().rstrip(".")
    if s in CURRENCY_ALIASES:
        return CURRENCY_ALIASES[s]
    return str(val).strip().upper()


def normalize_date(val: Optional[str]) -> Optional[str]:
    """
    Normalizes dates from multiple formats - 28-JUL-2026, 28/07/2026,
    07.07.2026, 2026-07-28, JUL-07-2026, "July 28, 2026", "28 July 2026" -
    into standard YYYY-MM-DD so comparison is never on raw strings.
    """
    if not val or is_empty_or_na(val):
        return None

    # Strip stray leading punctuation ("...": 29 Jul, 26" instead of "29
    # Jul, 26") that a label-adjacent value capture can leave behind - a
    # real date never starts with a colon/dash, so this is always safe.
    raw = re.sub(r"^[:\-\s]+", "", str(val).strip())

    # "July 28, 2026" / "Jul 28 2026"
    m = re.match(rf"^({_MONTH_ALT})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})$", raw, re.I)
    if m:
        month = MONTH_MAP[m.group(1).lower()]
        day = m.group(2).zfill(2)
        return f"{m.group(3)}-{month}-{day}"

    # "Aug.17.2026" - month-first, dot-separated with NO spaces at all
    # (seen on Japanese business documents: "DATE: Aug.17.2026").
    m = re.match(rf"^({_MONTH_ALT})\.(\d{{1,2}})\.(\d{{4}})$", raw, re.I)
    if m:
        month = MONTH_MAP[m.group(1).lower()]
        day = m.group(2).zfill(2)
        return f"{m.group(3)}-{month}-{day}"

    # "28 July 2026" / "28 Jul 2026"
    m = re.match(rf"^(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_ALT})\.?,?\s+(\d{{4}})$", raw, re.I)
    if m:
        month = MONTH_MAP[m.group(2).lower()]
        day = m.group(1).zfill(2)
        return f"{m.group(3)}-{month}-{day}"

    cleaned = raw.replace(".", "-").replace("/", "-")

    # "28-JUL-2026" / "07-JUL-2026"
    m = re.match(rf"^(\d{{1,2}})-({_MONTH_ALT})-(\d{{2,4}})$", cleaned, re.I)
    if m:
        day = m.group(1).zfill(2)
        month = MONTH_MAP[m.group(2).lower()]
        year = m.group(3)
        if len(year) == 2:
            year = f"20{year}"
        return f"{year}-{month}-{day}"

    # "JUL-07-2026"
    m = re.match(rf"^({_MONTH_ALT})-(\d{{1,2}})-(\d{{2,4}})$", cleaned, re.I)
    if m:
        month = MONTH_MAP[m.group(1).lower()]
        day = m.group(2).zfill(2)
        year = m.group(3)
        if len(year) == 2:
            year = f"20{year}"
        return f"{year}-{month}-{day}"

    # Numeric DD-MM-YYYY (or MM-DD-YYYY, ambiguous - DD-MM-YYYY assumed as
    # the dominant convention in the source documents this system targets)
    m = re.match(r"^(\d{1,2})-(\d{1,2})-(\d{2,4})$", cleaned)
    if m:
        p1 = m.group(1).zfill(2)
        p2 = m.group(2).zfill(2)
        year = m.group(3)
        if len(year) == 2:
            year = f"20{year}"
        return f"{year}-{p2}-{p1}"

    # ISO YYYY-MM-DD
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", cleaned)
    if m:
        year = m.group(1)
        month = m.group(2).zfill(2)
        day = m.group(3).zfill(2)
        return f"{year}-{month}-{day}"

    return normalize_text(val)


def normalize_date_alt(val: Optional[str]) -> Optional[str]:
    """The OTHER reading of a purely-numeric date ('08/03/2026' as
    MM-DD-YYYY instead of the DD-MM-YYYY normalize_date assumes), for
    when day and month are both <=12 and genuinely ambiguous. Returns
    None for every format normalize_date can already read unambiguously
    (month names remove the ambiguity entirely) - this only ever offers
    a SECOND candidate reading for the one shape that's truly ambiguous,
    never a guess about a date that's already clear.

    Real example: a Taiwanese freight forwarder's debit note prints
    "08/03/2026" meaning August 3 (their convention is month-first);
    Oracle's own value is unambiguous ("03-AUG-2026"). Neither reading is
    assumed correct in isolation - this is only used to check whether
    the ambiguous value could ALSO match a value that's already known.
    """
    if not val or is_empty_or_na(val):
        return None
    raw = re.sub(r"^[:\-\s]+", "", str(val).strip())
    cleaned = raw.replace(".", "-").replace("/", "-")
    m = re.match(r"^(\d{1,2})-(\d{1,2})-(\d{2,4})$", cleaned)
    if not m:
        return None
    p1, p2 = int(m.group(1)), int(m.group(2))
    if p1 > 12 or p2 > 12:
        return None  # not actually ambiguous - one position can only be a day
    year = m.group(3)
    if len(year) == 2:
        year = f"20{year}"
    return f"{year}-{m.group(1).zfill(2)}-{m.group(2).zfill(2)}"


def normalize_amount(val: Optional[Any]) -> Optional[Decimal]:
    """Parses '36,000' / '36000' / '36,000.00' / 'PKR 36,000' / 'Rs. 36,000'
    all to the precise Decimal 36000 - using Decimal (not float) throughout
    so monetary comparisons are never subject to binary floating-point
    rounding error."""
    if val is None or is_empty_or_na(val):
        return None
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        try:
            return Decimal(str(val))
        except InvalidOperation:
            return None

    s = str(val).strip()
    s = _CURRENCY_TOKEN_RE.sub("", s).strip()
    s = s.replace(" ", "")

    # European format: 1.202,00 -> 1202.00
    if re.match(r"^\d{1,3}(?:\.\d{3})*,\d{2}$", s):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")

    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    try:
        return Decimal(m.group(1))
    except InvalidOperation:
        return None


def amounts_equal(a: Optional[Decimal], b: Optional[Decimal]) -> bool:
    if a is None or b is None:
        return False
    return a.quantize(Decimal("0.01")) == b.quantize(Decimal("0.01"))


FIELD_NORMALIZERS = {
    "amount": normalize_amount,
    "date": lambda v: normalize_date(str(v)),
    "vendor": lambda v: normalize_vendor(str(v)),
    "invoice_id": lambda v: normalize_invoice_id(str(v)),
    "id": lambda v: normalize_id(str(v)),
    "currency": normalize_currency,
    "text": lambda v: normalize_text(str(v)),
}


def normalize_vendor_alias_map(rows: List[Tuple[str, str]]) -> Dict[str, str]:
    """Turns raw (alias_name, canonical_name) rows from the VendorAlias
    table into the normalized lookup verify_case expects."""
    return {normalize_vendor(alias): normalize_vendor(canonical) for alias, canonical in rows if alias and canonical}


def verify_case(
    oracle: ExtractedFields,
    supporting_docs: List[ExtractedFields],
    oracle_source_name: Optional[str] = None,
    vendor_aliases: Optional[Dict[str, str]] = None,
) -> VerificationSummary:
    """
    Compares Oracle payment information against all supporting evidence.
    Produces deterministic verification results with source document
    attribution. Status per field is one of:
      N/A          - Oracle has no applicable value for this field.
      MATCHED      - Oracle's value agrees with at least one supporting
                      document (after safe normalization).
      MISMATCH     - Supporting document(s) reliably contain a different
                      value than Oracle, with no ambiguity.
      MISSING      - Oracle requires a value but no supporting document has
                      any evidence for it at all.
      NEEDS_REVIEW - Extraction was ambiguous: supporting documents disagree
                      with each other, or Oracle's own value came from a
                      low-confidence OCR read and no corroborating match was
                      found (so a shown "mismatch" might just be a misread).
    A false MATCH is worse than a NEEDS_REVIEW in a finance system, so
    ambiguity is always surfaced rather than silently resolved.

    vendor_aliases: {normalize_vendor(alias): normalize_vendor(canonical)}
    - user-registered "these are the same vendor" rules (Settings ->
    Vendor Aliases), for real name variants no extraction heuristic could
    safely guess on its own (e.g. a subsidiary's local-market suffix).
    """
    vendor_aliases = vendor_aliases or {}
    # Due Date, Exchange Rate, and Job Number are deliberately excluded
    # from verification (per explicit request) - across every real case
    # this session, these three were consistently the least reliably
    # present fields across supporting documents (often genuinely absent
    # from the evidence, not an extraction bug), so they were dragging
    # the accuracy score down even when every field that actually matters
    # for payment verification matched cleanly. They are still extracted
    # and stored (harmless, may be useful later), just never compared,
    # scored, or shown in the verification results.
    fields_config = [
        ("Vendor Name", "vendor_name", "vendor"),
        ("Branch Location", "branch_location", "text"),
        ("Invoice Number", "invoice_number", "invoice_id"),
        ("Invoice Amount", "invoice_amount", "amount"),
        ("Currency", "currency", "currency"),
        ("Invoice Date", "invoice_date", "date"),
        ("MAWB / MBL", "mawb_mbl", "id"),
        ("HAWB / HBL", "hawb_hbl", "id"),
    ]

    items: List[VerificationItem] = []
    matched_count = 0
    mismatched_count = 0
    missing_count = 0
    na_count = 0
    needs_review_count = 0
    mismatches_list: List[str] = []
    missing_list: List[str] = []
    needs_review_list: List[str] = []

    oracle_low_confidence = bool(getattr(oracle, "ocr_low_confidence", False))

    for display_name, attr_name, field_type in fields_config:
        oracle_val = getattr(oracle, attr_name, None)

        if is_empty_or_na(oracle_val):
            na_count += 1
            items.append(
                VerificationItem(
                    field=display_name,
                    oracle_value=str(oracle_val) if oracle_val is not None else "N/A",
                    supporting_value="N/A",
                    source_document=None,
                    status="N/A",
                    details="Oracle does not contain an applicable value for this field."
                )
            )
            continue

        candidates: List[Tuple[Any, str]] = []
        for doc in supporting_docs:
            doc_val = getattr(doc, attr_name, None)
            if doc_val is not None and not is_empty_or_na(doc_val):
                candidates.append((doc_val, doc.source_document or "Supporting Document"))

        normalizer = FIELD_NORMALIZERS.get(field_type, FIELD_NORMALIZERS["text"])

        matched_candidate: Optional[Tuple[Any, str]] = None
        if field_type == "amount":
            o_num = normalizer(oracle_val)
            for c_val, c_source in candidates:
                if amounts_equal(o_num, normalizer(c_val)):
                    matched_candidate = (c_val, c_source)
                    break
        elif field_type == "text":
            o_norm = normalizer(oracle_val)
            for c_val, c_source in candidates:
                c_norm = normalizer(c_val)
                if o_norm and c_norm and (o_norm == c_norm or o_norm in c_norm or c_norm in o_norm):
                    matched_candidate = (c_val, c_source)
                    break
        elif field_type == "date":
            o_norm = normalizer(oracle_val)
            for c_val, c_source in candidates:
                c_norm = normalizer(c_val)
                # A purely-numeric date ("08/03/2026") is genuinely
                # ambiguous DD-MM vs MM-DD without a month name to
                # anchor it - if the default reading doesn't match, the
                # other legitimate reading of that SAME value might.
                # Oracle's own value is what's actually unambiguous here
                # (it's a payment record with a proper month name), so
                # this isn't guessing - it's checking the one value that
                # genuinely has two valid readings against a value that
                # only has one.
                if o_norm and (o_norm == c_norm or o_norm == normalize_date_alt(c_val)):
                    matched_candidate = (c_val, c_source)
                    break
        elif field_type == "vendor":
            o_norm = normalizer(oracle_val)
            o_canon = vendor_aliases.get(o_norm, o_norm)
            for c_val, c_source in candidates:
                c_norm = normalizer(c_val)
                c_canon = vendor_aliases.get(c_norm, c_norm)
                # Direct match first; a registered alias only kicks in
                # when the direct comparison disagrees - this can never
                # turn a real MISMATCH into a false MATCH except for the
                # exact pair the user themselves registered as equivalent.
                if o_norm and c_norm and (o_norm == c_norm or o_canon == c_canon):
                    matched_candidate = (c_val, c_source)
                    break
        else:
            o_norm = normalizer(oracle_val)
            for c_val, c_source in candidates:
                c_norm = normalizer(c_val)
                if o_norm and c_norm and o_norm == c_norm:
                    matched_candidate = (c_val, c_source)
                    break

        evidence_candidates = [EvidenceCandidate(value=str(c_val), source_document=c_source) for c_val, c_source in candidates]
        distinct_candidate_values = {normalizer(c_val) for c_val, _ in candidates if normalizer(c_val)}
        conflicting_sources = len(distinct_candidate_values) > 1

        # Every label-based extraction path came up empty (or wrong) for
        # this field, and there's no genuine multi-document disagreement
        # to preserve as NEEDS_REVIEW - real documents keep inventing new
        # label wordings for the same ID (MAWB No / M-B/L No / bare AWB /
        # Sea Waybill No / ...), so as a last resort, look for Oracle's
        # OWN value appearing as a standalone token anywhere in the
        # document, independent of what label (if any) precedes it. Only
        # for ID-shaped fields - a distinctive alphanumeric reference is
        # safe to search for this way; free-text fields like vendor name
        # are not (a longer name containing a shorter one as a real
        # substring is exactly the kind of difference that must NOT be
        # silently matched away).
        #
        # Deliberately NOT gated on "not conflicting_sources": a genuine
        # real-world case had one document's label-based extraction
        # truncate the MAWB at a stray OCR space ("217-0880") while a
        # DIFFERENT, non-conflicting document printed the exact same
        # number cleanly elsewhere in its raw text with no label at all
        # ("217-08805775") - the truncated value LOOKED like a conflict
        # against a third document's unrelated ID, but the true value was
        # still provably present. If Oracle's exact value is found this
        # way, that is stronger evidence than any of the noisy structured
        # candidates, so it wins even when they disagree with each other.
        if matched_candidate is None and field_type in ("id", "invoice_id"):
            o_norm_for_search = normalizer(oracle_val)
            for doc in supporting_docs:
                raw = getattr(doc, "raw_text", None)
                found = value_found_in_raw_text(o_norm_for_search, raw, normalizer)
                if not found and attr_name == "mawb_mbl":
                    found = awb_number_found_in_raw_text(o_norm_for_search, raw)
                if found:
                    matched_candidate = (oracle_val, doc.source_document or "Supporting Document")
                    break

        if matched_candidate is not None:
            # A value that exactly matches Oracle was found in at least one
            # supporting document - use it, even if OTHER supporting
            # documents contain a different value for this same field. A
            # per-document extraction miss elsewhere (a neighbouring column
            # bleeding in, an unrelated line accidentally recognized as this
            # field) is noise, not a real conflict - the genuine question
            # ("does the correct value appear somewhere in the evidence?")
            # already has a clear yes.
            matched_count += 1
            items.append(
                VerificationItem(
                    field=display_name,
                    oracle_value=str(oracle_val),
                    supporting_value=str(matched_candidate[0]),
                    source_document=matched_candidate[1],
                    status="MATCHED",
                    details=f"The value was verified and matches Oracle information (found in {matched_candidate[1]}).",
                    candidates=evidence_candidates,
                    conflicting_sources=False,
                )
            )
        elif conflicting_sources:
            # No candidate matched Oracle, AND the supporting documents
            # disagree with each other - genuinely ambiguous, surface this
            # for manual review rather than guessing which one (if either)
            # is right.
            needs_review_count += 1
            cand_vals_str = " | ".join(str(c[0]) for c in candidates)
            cand_sources_str = ", ".join(dict.fromkeys(c[1] for c in candidates))
            items.append(
                VerificationItem(
                    field=display_name,
                    oracle_value=str(oracle_val),
                    supporting_value=cand_vals_str,
                    source_document=cand_sources_str,
                    status="NEEDS_REVIEW",
                    details=f"Supporting documents disagree with each other on this field ('{cand_vals_str}') - resolve the conflict manually rather than relying on an automatic match.",
                    candidates=evidence_candidates,
                    conflicting_sources=True,
                )
            )
            needs_review_list.append(f"{display_name}: conflicting supporting values '{cand_vals_str}'")
        elif len(candidates) > 0:
            cand_vals_str = " | ".join(str(c[0]) for c in candidates)
            cand_sources_str = ", ".join(dict.fromkeys(c[1] for c in candidates))
            if oracle_low_confidence:
                # Oracle's own value came from a low-confidence OCR read -
                # this "mismatch" may just be a misread, not a genuine
                # discrepancy, so it needs a human to confirm either way.
                needs_review_count += 1
                items.append(
                    VerificationItem(
                        field=display_name,
                        oracle_value=str(oracle_val),
                        supporting_value=cand_vals_str,
                        source_document=cand_sources_str,
                        status="NEEDS_REVIEW",
                        details=f"Oracle's value was extracted via low-confidence OCR and does not match the supporting document(s) ('{cand_vals_str}') - please confirm the Oracle value manually before treating this as a mismatch.",
                        candidates=evidence_candidates,
                        conflicting_sources=False,
                    )
                )
                needs_review_list.append(f"{display_name}: Oracle value '{oracle_val}' (low OCR confidence) vs Supporting '{cand_vals_str}'")
            else:
                mismatched_count += 1
                items.append(
                    VerificationItem(
                        field=display_name,
                        oracle_value=str(oracle_val),
                        supporting_value=cand_vals_str,
                        source_document=cand_sources_str,
                        status="MISMATCH",
                        details=f"The supporting document(s) contain a different value: '{cand_vals_str}' vs Oracle '{oracle_val}'.",
                        candidates=evidence_candidates,
                        conflicting_sources=False,
                    )
                )
                mismatches_list.append(f"{display_name}: Oracle '{oracle_val}' vs Supporting '{cand_vals_str}'")
        else:
            missing_count += 1
            items.append(
                VerificationItem(
                    field=display_name,
                    oracle_value=str(oracle_val),
                    supporting_value="Not detected",
                    source_document=None,
                    status="MISSING",
                    details="The Oracle value exists, but no corresponding value was detected across any supporting documents.",
                    candidates=[],
                    conflicting_sources=False,
                )
            )
            missing_list.append(f"{display_name}: Oracle '{oracle_val}' not found in supporting documents")

    ocr_documents_used: List[str] = []
    low_confidence_documents: List[str] = []
    if getattr(oracle, "requires_ocr", False):
        ocr_documents_used.append(oracle_source_name or "Oracle Document")
    if oracle_low_confidence:
        low_confidence_documents.append(oracle_source_name or "Oracle Document")
    for doc in supporting_docs:
        name = doc.source_document or "Supporting Document"
        if getattr(doc, "requires_ocr", False):
            ocr_documents_used.append(name)
        if getattr(doc, "ocr_low_confidence", False):
            low_confidence_documents.append(name)

    total_applicable = matched_count + mismatched_count + missing_count + needs_review_count
    if total_applicable == 0:
        score = 100.0
    else:
        score = round((matched_count / total_applicable) * 100.0, 1)

    overall_status = "PASSED" if (mismatched_count == 0 and missing_count == 0 and needs_review_count == 0) else "NEEDS_REVIEW"

    # Buying Rate verification is a separate, additional check - a
    # negotiated freight rate correspondence isn't one of the standard
    # Oracle fields, so it's surfaced as its own section rather than
    # folded into the field-by-field score above. Returns None (section
    # omitted entirely) when no correspondence thread is present at all.
    buying_rate_verification = verify_buying_rate(supporting_docs)

    return VerificationSummary(
        completed=True,
        total_applicable=total_applicable,
        matched=matched_count,
        mismatched=mismatched_count,
        missing=missing_count,
        na_count=na_count,
        needs_review=needs_review_count,
        score=score,
        overall_status=overall_status,
        items=items,
        mismatches=mismatches_list,
        missing_items=missing_list,
        needs_review_items=needs_review_list,
        ocr_documents_used=ocr_documents_used,
        low_confidence_documents=low_confidence_documents,
        buying_rate_verification=buying_rate_verification,
    )
