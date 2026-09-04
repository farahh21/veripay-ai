"""Structured field extraction for Oracle payment documents and supporting
evidence documents (invoices, HBL/MBL, HAWB/MAWB, debit notes, etc.).

Oracle documents are parsed table-first: Oracle's payment-request export is
a genuine positional table (header row, then a data row), and naive
line-splitting or "Label: Value" regexes do not reliably survive real
exports where pdfplumber's flat text extraction collapses an entire header
row (and an entire data row) into a single line. Table extraction preserves
the header->cell relationship regardless of how the flattened text looks.

Supporting documents are free-form (invoices, shipping documents) so they
are parsed with a combination of table-cell key/value scanning followed by
label:value regex scanning - never by filename.
"""
import re
from typing import List, Optional

from app.schemas.payment import ExtractedFields
from app.services.buying_rate import is_correspondence_thread
from app.services.text_utils import (
    clean_str,
    combine_branch_location,
    detect_document_type,
    is_garbage_value,
    match_header,
    parse_numeric_amount,
)


# ---------------------------------------------------------------------------
# Oracle payment document
# ---------------------------------------------------------------------------
def parse_oracle_document(text: str, tables: List[List[List[Optional[str]]]]) -> ExtractedFields:
    fields = _parse_oracle_from_tables(tables)
    if fields is not None:
        return fields

    # Fall back to regex label:value scanning for Oracle exports that are
    # not laid out as a positional table.
    fields = _parse_oracle_from_regex(text)
    _apply_row_candidate_vendor(fields, text)
    return fields


# ---------------------------------------------------------------------------
# Row reconstruction for Oracle text that has NO table/coordinate structure
# at all (pasted text, or the flattened text layer of an OCR'd screenshot).
#
# Oracle's payment-request row always follows a fixed field order:
#   SR No, Request No, Payment Type, Mode Of Payment, VENDOR NAME (1+ words),
#   Branch, Location, Invoice No, Invoice Date, Due Date, Amount, Currency, ...
#
# "Payment Type" and "Mode Of Payment" are drawn from a small, known
# vocabulary ("Local"/"International", "Online"/"Cheque"/...), which makes a
# reliable anchor for where the vendor name STARTS. Where it ENDS is found
# from a real, observable formatting convention rather than a guess: Oracle
# renders the vendor name in ALL CAPS and the branch/city name in Title
# Case, so the vendor is the leading run of all-caps tokens immediately
# after the anchor. Verified against both real Oracle samples in this repo
# ("ARKAS LOGISTICS S.A." and "SEA HAWK SHIPPING LINE") before being wired
# in here.
# ---------------------------------------------------------------------------
_PAYMENT_TYPE_RE = r"(?:Local|International)"
_MODE_OF_PAYMENT_RE = r"(?:Online|Cheque|Cash|Bank\s*Transfer|Wire|Direct|Draft|Cross\s*Cheque|Pay\s*Order|RTGS)"
_ROW_ANCHOR_RE = re.compile(rf"\b{_PAYMENT_TYPE_RE}\s+{_MODE_OF_PAYMENT_RE}\s+", re.I)
_ROW_DATE_FULLMATCH_RE = re.compile(r"\d{1,2}[-/](?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC|\d{1,2})[-/]\d{4}", re.I)
_ROW_CURRENCY_FULLMATCH_RE = re.compile(r"(?:PKR|USD|EUR|GBP|AED|CNY|JPY|SAR|CAD|CHF)", re.I)

# Bounded day/numeric-month fragments - used anywhere a bare (unlabelled)
# numeric date candidate is matched, so a phone/fax number formatted like
# "81-6-6444" (country code - area code - number) can never be misread as
# day=81, month=6. A real day is 1-31 and a real numeric month is 1-12;
# nothing else printed near a document ever coincidentally satisfies BOTH
# bounds at once the way a raw "any 1-2 digits" check does.
_BOUNDED_DAY_RE = r"(?:0?[1-9]|[12][0-9]|3[01])"
_BOUNDED_MONTH_NUM_RE = r"(?:0?[1-9]|1[0-2])"
# A real invoice year is always 19xx/20xx - without this bound, a bare
# "\d{4}" after a day/month pair also matches the tail of an unrelated
# ID number (a real case: "Sale Tax No. 04-04-6217-001-64" misread as
# day=04, month=04, year=6217).
_BOUNDED_YEAR_RE = r"(?:19|20)\d{2}"

# A date value after a label, in any of the real shapes seen in actual
# documents: "01-JUL-2026" / "01/07/2026" (dash, slash or dot separated),
# "2026-07-01" (ISO), "01 Jul, 2026" / "1 July 2026" (day-first, space-
# separated with an optional comma), "Jul 30, 2026" (US-style MONTH-first
# with a comma before the year), or "Aug.17.2026" (month-first, dot-
# separated with NO spaces at all - seen on Japanese business documents).
_DATE_VALUE_RE = r"([0-9]{1,2}[-/.][A-Za-z0-9]{2,3}[-/.][0-9]{2,4}|[0-9]{4}[-/.][0-9]{1,2}[-/.][0-9]{1,2}|[0-9]{1,2}\s+[A-Za-z]{3,9},?\s+[0-9]{2,4}|[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{2,4}|[A-Za-z]{3,9}\.[0-9]{1,2}\.[0-9]{2,4})"

# Some real Oracle exports omit the leading "SR No / Request No / Payment
# Type / Mode Of Payment" columns entirely and go straight from the header
# row to "Vendor Name". _ROW_ANCHOR_RE can't anchor on those (they're not
# present), so this reads the document's OWN declared column header - which
# an Oracle export always prints - as a second, equally direct anchor: the
# data row starts wherever the header row's own text ends.
_HEADER_COLUMNS_RE = re.compile(
    r"Vendor\s*Name\s+Branch\s+Location\s+Invoice\s*No\.?\s+Invoice\s*Date\s+Due\s*Date\s+Amount\s+Currency\s+"
    r"Exchange\s*Rate\s+MAWB\s*/?\s*MBL[_\s]*NUM\s+HAWB\s*/?\s*HBL[_\s]*NUM\s+Job\s*Number\s*",
    re.I,
)


def _row_start_positions(flat: str) -> List[int]:
    positions = [m.end() for m in _ROW_ANCHOR_RE.finditer(flat)]
    if not positions:
        positions = [m.end() for m in _HEADER_COLUMNS_RE.finditer(flat)]
    return positions


# Oracle's real row order is "SR No, Request No, Payment Type, Mode Of
# Payment, VENDOR NAME..." - a real row: "1 202608084 International
# Online GRAND FORWARDING LIMITED ...". _ROW_ANCHOR_RE anchors on
# "Payment Type Mode Of Payment" and its END becomes row_start, so the
# Request No (and SR No before it) sit just BEFORE the anchor's START,
# never captured by anything reading forward from row_start. Request No
# is always the LAST bare number before the anchor (SR No, if present at
# all, is the one before that) - a plain digit run, never glued to a
# currency code, date, or other alphanumeric ID.
_BARE_NUMBER_RE = re.compile(r"\b(\d{3,12})\s*$")


def _request_number_before_anchor(flat: str, anchor_start: int) -> Optional[str]:
    m = _BARE_NUMBER_RE.search(flat[:anchor_start])
    return m.group(1) if m else None


def _token_or_none(token: Optional[str]) -> Optional[str]:
    # "N-A" (hyphen instead of slash) is a real Oracle export variant - a
    # real row had "... N-A ... HWKHI2601145 ..." for MAWB_MBL_NUM.
    if not token or token.strip().upper() in ("N/A", "NA", "N-A", "-", ""):
        return None
    return token


def _extract_oracle_row_candidates(text: str) -> List[dict]:
    """Finds every Oracle payment-request row in flattened text and, for
    EACH one, extracts its complete field set from that row's OWN bounded
    span only (up to the next row, or end of text) - so when several rows
    exist, fields can never be mixed across rows (e.g. one row's vendor
    paired with a different row's invoice number)."""
    non_empty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    flat = " ".join(non_empty_lines)
    starts = _row_start_positions(flat)
    # Maps each anchor's END (= row_start, used everywhere below) back to
    # its OWN START, so the Request No sitting just before the anchor can
    # be read too - see _request_number_before_anchor. Only ever built
    # from _ROW_ANCHOR_RE matches (never the _HEADER_COLUMNS_RE fallback,
    # which is used for exports that omit the SR No/Request No columns
    # entirely - there's genuinely nothing to find there).
    anchor_ends_to_starts = {m.end(): m.start() for m in _ROW_ANCHOR_RE.finditer(flat)}
    candidates: List[dict] = []

    # Parallel [start, end) span of each original line within `flat`, so a
    # row that spans exactly one real line (the overwhelmingly common
    # case - see the tab-column path below) can be bounded at its own
    # line end rather than running on into whatever text follows (e.g. an
    # "Action History" section with no tabs of its own, which would
    # otherwise all get swallowed into the row's last column).
    line_spans: List[Tuple[int, int]] = []
    _pos = 0
    for _line in non_empty_lines:
        line_spans.append((_pos, _pos + len(_line)))
        _pos += len(_line) + 1  # +1 for the joining space

    for row_idx, row_start in enumerate(starts):
        anchor_start = anchor_ends_to_starts.get(row_start)
        request_number = _request_number_before_anchor(flat, anchor_start) if anchor_start is not None else None
        row_end = starts[row_idx + 1] if row_idx + 1 < len(starts) else len(flat)
        line_end = next((end for start, end in line_spans if start <= row_start < end), row_end)
        row_text = flat[row_start:min(row_end, line_end)]
        # The all-caps token path below is NOT bounded to the line end -
        # it may legitimately need to read past it (e.g. a table row that
        # wraps mid-cell), so it keeps using the wider row_start:row_end
        # span computed above.
        full_row_text = flat[row_start:row_end]

        # Oracle's own export/email often preserves the original
        # tab-delimited column structure - when it does, read each field
        # by its exact column position (matching the header row's own
        # declared order) instead of the all-caps heuristic below, which
        # assumes the vendor name is rendered in pure caps and silently
        # rejects the entire row when it isn't (a real case: "Linkinpartner
        # Europe GmbH", in ordinary mixed case). Only trusted when there
        # are enough tab-separated columns to be confident this really is
        # the row's original structure, not incidental tabs elsewhere.
        tab_cols = [c.strip() for c in row_text.split("\t")]
        if len(tab_cols) >= 10:
            col_names = [
                "vendor_name", "branch", "location", "row_invoice_number", "invoice_date",
                "due_date", "invoice_amount", "currency", "exchange_rate", "mawb_mbl", "hawb_hbl", "job_number",
            ]
            row_map = dict(zip(col_names, tab_cols))
            vendor = clean_str(row_map.get("vendor_name"))
            if vendor and not is_garbage_value(vendor):
                currency_token = row_map.get("currency")
                candidates.append({
                    "vendor_name": vendor,
                    "request_number": request_number,
                    "branch_location": combine_branch_location(_token_or_none(row_map.get("branch")), _token_or_none(row_map.get("location"))),
                    "row_invoice_number": _token_or_none(row_map.get("row_invoice_number")),
                    "invoice_date": _token_or_none(row_map.get("invoice_date")),
                    "due_date": _token_or_none(row_map.get("due_date")),
                    "invoice_amount": parse_numeric_amount(_token_or_none(row_map.get("invoice_amount"))),
                    "currency": currency_token.upper() if currency_token and _ROW_CURRENCY_FULLMATCH_RE.fullmatch(currency_token) else None,
                    "exchange_rate": parse_numeric_amount(_token_or_none(row_map.get("exchange_rate"))),
                    "mawb_mbl": _token_or_none(row_map.get("mawb_mbl")),
                    "hawb_hbl": _token_or_none(row_map.get("hawb_hbl")),
                    "job_number": _token_or_none(row_map.get("job_number")),
                })
                continue

        tokens = full_row_text.split()

        vendor_tokens: List[str] = []
        for t in tokens:
            if re.search(r"[a-z]", t):
                break
            vendor_tokens.append(t)
            if len(vendor_tokens) >= 8:  # sane upper bound on a company name
                break
        if not vendor_tokens:
            continue
        vendor = clean_str(" ".join(vendor_tokens))
        if not vendor or is_garbage_value(vendor):
            continue

        rest_tokens = tokens[len(vendor_tokens):]
        branch_location_tokens: List[str] = []
        for t in rest_tokens[:4]:
            if re.search(r"\d", t):
                break
            branch_location_tokens.append(t)
        # First token is conventionally the branch name; the rest (often
        # "<branch> Office") is the location - match the table parser's
        # "Branch (Location)" formatting instead of leaving them run together.
        branch_location = None
        if branch_location_tokens:
            branch = branch_location_tokens[0]
            location = " ".join(branch_location_tokens[1:]) or None
            branch_location = combine_branch_location(branch, location)

        # Everything else in this row's own field set is read by CONSUMING
        # tokens strictly in Oracle's fixed field order - Invoice No,
        # Invoice Date, Due Date, Amount, Currency, Exchange Rate, MAWB,
        # HAWB, Job Number (verified against both real Oracle samples in
        # this repo). A regex-then-filter-then-reassign-by-position
        # approach silently shifts every field after the first "N/A" -
        # which IS how Oracle marks a genuinely inapplicable value (e.g.
        # MAWB/MBL for a purely local shipment) - so this consumes one
        # positional slot per field regardless of whether it's a real
        # value or an explicit N/A placeholder.
        remaining = list(rest_tokens[len(branch_location_tokens):])

        def take() -> Optional[str]:
            return remaining.pop(0) if remaining else None

        row_invoice_number = _token_or_none(take())
        invoice_date = take() if remaining and _ROW_DATE_FULLMATCH_RE.fullmatch(remaining[0]) else None
        due_date = take() if remaining and _ROW_DATE_FULLMATCH_RE.fullmatch(remaining[0]) else None
        amount = parse_numeric_amount(_token_or_none(take()))
        currency_token = take()
        currency = currency_token.upper() if currency_token and _ROW_CURRENCY_FULLMATCH_RE.fullmatch(currency_token) else None
        exchange_rate = parse_numeric_amount(_token_or_none(take()))
        mawb = _token_or_none(take())
        hawb = _token_or_none(take())
        job_number = _token_or_none(take())

        candidates.append({
            "vendor_name": vendor,
            "request_number": request_number,
            "branch_location": branch_location,
            "row_invoice_number": row_invoice_number,
            "invoice_date": invoice_date,
            "due_date": due_date,
            "invoice_amount": amount,
            "currency": currency,
            "exchange_rate": exchange_rate,
            "mawb_mbl": mawb,
            "hawb_hbl": hawb,
            "job_number": job_number,
        })

    return candidates


def _loose_id(val: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(val).upper()) if val else ""


def _normalize_vendor_loose(val: Optional[str]) -> str:
    return " ".join(str(val).split()).lower() if val else ""


def _apply_row_candidate_vendor(fields: ExtractedFields, text: str) -> None:
    """Fills vendor_name (and any other still-empty fields) from row
    reconstruction, WITHOUT overwriting anything already found by a more
    direct method. All filled-in fields come from the SAME chosen row, so
    they can never be inconsistent with each other - including when
    vendor_name was already found some other way: in that case, ONLY a row
    whose own vendor matches it is used to fill in the rest, rather than
    risking attaching a different row's invoice/amount/dates to it. When
    multiple candidate rows exist and vendor is not yet known, prefers the
    row whose own invoice number matches the field already extracted
    elsewhere (cross-field consistency); otherwise - with no external
    signal to say which of several genuinely different payment rows is the
    one being verified - uses the first/topmost row. This is a documented,
    deterministic rule, never a guess, and no other row's data is ever
    allowed to leak into the result."""
    candidates = _extract_oracle_row_candidates(text)
    if not candidates:
        return

    chosen: Optional[dict] = None
    if fields.vendor_name:
        known_vendor = _normalize_vendor_loose(fields.vendor_name)
        matches = [c for c in candidates if _normalize_vendor_loose(c["vendor_name"]) == known_vendor]
        chosen = matches[0] if matches else None
    else:
        chosen = candidates[0]
        if len(candidates) > 1 and fields.invoice_number:
            known = _loose_id(fields.invoice_number)
            matches = [c for c in candidates if c["row_invoice_number"] and _loose_id(c["row_invoice_number"]) == known]
            if matches:
                chosen = matches[0]

    if chosen is None:
        return

    # A successfully anchored row is derived from strict, in-order token
    # consumption within ONE bounded span - structurally more trustworthy
    # than a whole-text regex scan with an optional (not required) label
    # separator, which can latch onto header text or a neighboring row.
    # Every field this row supplies therefore OVERWRITES (not just fills
    # gaps in) whatever the earlier, weaker pass produced.
    for attr in (
        "vendor_name", "request_number", "branch_location", "row_invoice_number", "invoice_date", "due_date",
        "invoice_amount", "currency", "exchange_rate", "mawb_mbl", "hawb_hbl", "job_number",
    ):
        target_attr = "invoice_number" if attr == "row_invoice_number" else attr
        if chosen.get(attr) not in (None, ""):
            setattr(fields, target_attr, chosen[attr])


def _parse_oracle_from_tables(tables: List[List[List[Optional[str]]]]) -> Optional[ExtractedFields]:
    for table in tables:
        if len(table) < 2:
            continue

        header_row = table[0]
        col_map = {}
        for idx, cell in enumerate(header_row):
            canonical = match_header(cell)
            if canonical and canonical not in col_map:
                col_map[canonical] = idx

        # This table must look like the Oracle payment-request row to qualify.
        if "vendor_name" not in col_map and "invoice_number" not in col_map:
            continue

        def cell_at(row: List[Optional[str]], key: str) -> Optional[str]:
            idx = col_map.get(key)
            if idx is None or idx >= len(row):
                return None
            return row[idx]

        for row in table[1:]:
            if not row or all(c is None or str(c).strip() == "" for c in row):
                continue

            vendor_name = clean_str(cell_at(row, "vendor_name"))
            invoice_number = clean_str(cell_at(row, "invoice_number"))
            if not vendor_name and not invoice_number:
                continue

            fields = ExtractedFields()
            fields.vendor_name = vendor_name
            fields.request_number = clean_str(cell_at(row, "request_no"))
            fields.branch_location = combine_branch_location(cell_at(row, "branch"), cell_at(row, "location"))
            fields.invoice_number = invoice_number
            fields.invoice_date = clean_str(cell_at(row, "invoice_date"))
            fields.due_date = clean_str(cell_at(row, "due_date"))
            fields.invoice_amount = parse_numeric_amount(cell_at(row, "invoice_amount"))
            fields.currency = clean_str(cell_at(row, "currency"))
            fields.exchange_rate = parse_numeric_amount(cell_at(row, "exchange_rate"))
            fields.mawb_mbl = clean_str(cell_at(row, "mawb_mbl"))
            fields.hawb_hbl = clean_str(cell_at(row, "hawb_hbl"))
            fields.job_number = clean_str(cell_at(row, "job_number"))
            return fields

    return None


def _parse_oracle_from_regex(text: str) -> ExtractedFields:
    fields = ExtractedFields()
    flat_text = " ".join(line.strip() for line in text.splitlines() if line.strip())

    def find(pattern: str) -> Optional[str]:
        m = re.search(pattern, flat_text, re.I)
        return clean_str(m.group(1)) if m else None

    fields.vendor_name = find(r"Vendor\s*Name\s*[:\-]\s*([A-Za-z0-9\s&.,()'-]+?)(?=\s+(?:Branch|Location|Invoice|Due|Amount|$))")
    fields.invoice_number = find(r"Invoice\s*(?:No|Number|#)\.?\s*[:\-]?\s*([A-Za-z0-9\-\/._]{3,})")
    fields.invoice_date = find(r"Invoice\s*Date\s*[:\-]?\s*([0-9]{1,2}[-/][A-Za-z0-9]{2,3}[-/][0-9]{2,4}|[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2})")
    fields.due_date = find(r"Due\s*Date\s*[:\-]?\s*([0-9]{1,2}[-/][A-Za-z0-9]{2,3}[-/][0-9]{2,4}|[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2})")
    fields.currency = find(r"\b(PKR|USD|EUR|GBP|AED|CNY|JPY|SAR)\b")
    fields.mawb_mbl = find(r"(?:MAWB[_\s\/\-]*MBL|MAWB|MBL)(?:[_\s\/\-]*(?:NUM|NO|#))?\s*[:\-]?\s*([A-Za-z0-9\-]{5,})")
    fields.hawb_hbl = find(r"(?:HAWB[_\s\/\-]*HBL|HAWB|HBL|Bill\s*of\s*Lading)(?:[_\s\/\-]*(?:NUM|NO|#))?\s*[:\-]?\s*([A-Za-z0-9\-]{5,})")
    fields.job_number = find(r"Job\s*(?:Number|No)\.?\s*[:\-]?\s*([A-Za-z0-9\-\/]{4,})")
    fields.branch_location = find(r"(?:Branch\s*Location|Branch)\s*[:\-]\s*([A-Za-z][A-Za-z ]{2,30})")

    amount_match = re.search(r"(?:Invoice\s+Amount|Total\s+Amount|Amount)\s*[:\-]?\s*(?:PKR|USD|EUR|GBP|Rs\.?)?\s*([0-9,]+(?:\.[0-9]+)?)", flat_text, re.I)
    if amount_match:
        fields.invoice_amount = parse_numeric_amount(amount_match.group(1))

    rate_match = re.search(r"Exchange\s*Rate\s*[:\-]?\s*([0-9]+(?:\.[0-9]+)?)", flat_text, re.I)
    if rate_match:
        fields.exchange_rate = parse_numeric_amount(rate_match.group(1))

    return fields


def parse_oracle_document_from_text(text: str) -> ExtractedFields:
    """Parses Oracle payment data pasted directly as text (no PDF/table
    structure available).

    vendor_name recovery for a single-space-separated tabular paste (header
    row then data row, no colons, no column padding) does NOT depend on
    position: it uses row reconstruction (`_apply_row_candidate_vendor`),
    anchoring on the small known Payment-Type/Mode-Of-Payment vocabulary and
    reading the vendor as the leading run of ALL-CAPS tokens that follows -
    a real, observable Oracle formatting convention, not a guess. When
    multiple candidate rows are present, the row whose own invoice number
    matches the independently-extracted invoice number is preferred.
    """
    fields = _parse_oracle_from_regex(text)

    # Row reconstruction runs BEFORE the row-unaware fallback below: it
    # extracts every field from ONE consistent row, so it must get first
    # claim on each field. If the row-unaware scan ran first on text with
    # multiple payment rows, it could plant one row's HAWB next to another
    # row's amount before the row-aware logic ever got a chance to correct it.
    _apply_row_candidate_vendor(fields, text)

    # Whatever is STILL missing (e.g. text with no Payment-Type/Mode-Of-
    # Payment row structure at all) falls back to the same pattern-based
    # heuristics used for supporting documents - these work on plain text
    # because they match distinctive formats (currency-adjacent numbers,
    # date shapes, ID shapes) rather than relying on table/column position.
    fallback = parse_supporting_document(text, tables=[], filename="Pasted Oracle Text", used_ocr=False)
    for attr in (
        "invoice_number", "invoice_amount", "currency", "invoice_date",
        "due_date", "exchange_rate", "mawb_mbl", "hawb_hbl", "job_number",
    ):
        if getattr(fields, attr, None) in (None, "") and getattr(fallback, attr, None) not in (None, ""):
            setattr(fields, attr, getattr(fallback, attr))

    return fields


# ---------------------------------------------------------------------------
# Supporting documents (invoices, HBL/MBL, HAWB/MAWB, debit notes, ...)
# ---------------------------------------------------------------------------
def parse_supporting_document(
    text: str,
    tables: List[List[List[Optional[str]]]],
    filename: str,
    used_ocr: bool = False,
    positional_pairs: Optional[dict] = None,
) -> ExtractedFields:
    fields = ExtractedFields(source_document=filename)
    fields.document_type = detect_document_type(text)

    # Pass 1: word-position label/value recovery - for documents whose
    # layout (label line + value line stacked, or a label followed by its
    # value with no gridline) defeats table detection entirely. See
    # pdf_extractor.extract_positional_pairs for why this is needed. This
    # runs BEFORE the table-cell pass: pdfplumber's automatic table-grid
    # detection infers column boundaries from whitespace gaps alone when a
    # document has no real ruling, and can fragment a single token at an
    # arbitrary point ("2607889" -> "2607" | "889" as separate cells) -
    # observed on a real invoice. The word-position pass reads actual word
    # boundaries instead and has proven more reliable, so it gets first
    # claim; the table pass then only fills in what it didn't find.
    for key, value in (positional_pairs or {}).items():
        setattr(fields, key, value)

    # Pass 2: scan any table rows for a label cell followed by a value cell.
    table_values = _extract_kv_pairs_from_tables(tables)
    for key, value in table_values.items():
        if getattr(fields, key, None) in (None, ""):
            setattr(fields, key, value)

    # Pass 3: regex scanning for whatever wasn't found above.
    # A page that needed OCR is inherently noisier, so heuristics that rely
    # on an EXPLICIT label immediately followed by the value are kept, but
    # the loosest "search anywhere for a bare token" heuristics are skipped
    # for OCR'd content - better to leave a field unset than to invent it
    # from OCR noise.
    strict = used_ocr
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    flat_text = " ".join(lines)

    if not fields.vendor_name:
        fields.vendor_name = _find_vendor(lines, flat_text, strict=strict)

    if not fields.invoice_number:
        # The value capture here is bounded (no spaces/letters run-on risk),
        # so an explicit separator isn't required for safety - "Invoice No
        # SHS-JI-967/27" (space only, no colon) is a valid real layout too.
        # "Invoice #:" (a bare hash instead of "No"/"Number") is its own
        # explicit alternative, AND the separator itself allows "#" too
        # ("Invoice No# 123") - both appear on real US-style invoices.
        m = re.search(r"(?:Invoice\s*No|Invoice\s*Number|Invoice\s*#|Inv\s*#|Inv\s*No|Debit\s*Note\s*No)\.?\s*[:\-#]?\s*([A-Za-z0-9\-\/._]{3,40})", text, re.I)
        if m:
            cand = clean_str(m.group(1))
            if cand and cand.lower() not in ["reference", "sales", "sale", "rep", "date", "invoice"]:
                fields.invoice_number = cand
        if not fields.invoice_number and not strict:
            m = re.search(r"\b(EA\d{6,}|INV-\d+|[A-Z]{2,4}-[A-Z]{2,4}-\d+\/\d+)\b", flat_text, re.I)
            if m:
                fields.invoice_number = clean_str(m.group(1))
        if not fields.invoice_number:
            # A real Japanese freight forwarder's advice document labels
            # its invoice reference "[INVOICE] REF.NO. OEA26080011-F1" -
            # here OCR/text-extraction mangled it to "[LINVOICE]] REF.NO.
            # ...", so "NVOICE" (tolerating a missing/extra bracket letter)
            # is matched instead of the exact word. "REF.NO." alone is NOT
            # trusted as an invoice-number label anywhere else - a bare
            # "Ref No" often names something else entirely (a PO/booking
            # reference) - only right after this specific INVOICE context.
            m = re.search(r"NVOICE\]*\s*REF\.?\s*NO\.?\s*[:\-]?\s*([A-Za-z0-9\-\/._]{3,40})", text, re.I)
            if m:
                fields.invoice_number = clean_str(m.group(1))

    if fields.invoice_amount is None:
        # Value capture is numeric-only (no spaces/letters), so it's safe to
        # allow a bare space instead of requiring a colon/dash - "Total
        # Amount 36,537.00" is an extremely common real layout. A bare
        # "Total" (no "Amount"/"Charge" qualifier) is its own alternative -
        # excluded from matching "Sub Total" via the negative lookbehind, so
        # the real grand total is found instead of the subtotal above it. A
        # bare "$" is accepted alongside the ISO currency codes as a prefix
        # ("Total: $410.00" - a US-issued invoice's only currency signal is
        # often the symbol itself, never the word "USD").
        # "Sub Total"/"Sub-Total"/"SUB. TOTAL"/"Subtotal" all appear in real
        # documents (the last one right before the real grand total, as
        # e.g. "SUB. TOTAL(JPY) JPY 38,965 ... GRAND TOTAL(PY) JPY 43,765")
        # - every separator variant is excluded so the bare "Total"
        # alternative only ever matches the real grand total, not the
        # subtotal above it.
        m = re.search(r"(?:Total\s*Amount|Amount\s*Due|Total\s*Payable|Gross\s*Amount|Invoice\s*Amount|Total\s*Charge|(?<!Sub )(?<!Sub-)(?<!Sub\.)(?<!Sub\. )\bTotal\b)\s*(?:\([^)]*\))?\s*[:\-#]?\s*(?:PKR|USD|EUR|GBP|AED|CNY|JPY|SAR|CAD|CHF|Rs\.?|\$)?\s*([0-9][0-9.,]*)", text, re.I)
        if m:
            fields.invoice_amount = parse_numeric_amount(m.group(1))
        if fields.invoice_amount is None and not strict:
            m = re.search(r"(\d{1,3}(?:\.\d{3})*,\d{2})\s*(?:USD|EUR|GBP|PKR)", flat_text, re.I)
            if m:
                fields.invoice_amount = parse_numeric_amount(m.group(1))
        if fields.invoice_amount is None:
            # A debit/credit-styled invoice can state its final payable
            # figure as a standalone "DEBIT USD 2,250.00" line instead of
            # any "Total" wording at all - real case: a "... Unit QTY
            # Curr. Unit Price Debit Credit" charges table, with the
            # actual grand total on its own separate "DEBIT USD 2,250.00"
            # line further down. Checked BEFORE the generic bare "number
            # CURRENCY" fallback below, which would otherwise misread
            # THIS row's own "1 USD" (a QTY of 1, immediately followed by
            # the Curr. column) as if it were a $1 amount.
            m = re.search(r"\bDEBIT\b[ \t]*[:\-]?[ \t]*(?:PKR|USD|EUR|GBP|AED|CNY|JPY|SAR|CAD|CHF)[ \t]*([0-9][0-9,]*(?:\.[0-9]+)?)\b", text, re.I)
            if m:
                fields.invoice_amount = parse_numeric_amount(m.group(1))
        if fields.invoice_amount is None and not strict:
            m = re.search(r"([0-9,]+(?:\.[0-9]+)?)\s+(PKR|USD|EUR|GBP)", flat_text, re.I)
            if m:
                fields.invoice_amount = parse_numeric_amount(m.group(1))
        if fields.invoice_amount is None and not strict:
            # Last resort: a bare dollar-sign-prefixed amount anywhere in
            # the document, with no label at all nearby.
            m = re.search(r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)", flat_text)
            if m:
                fields.invoice_amount = parse_numeric_amount(m.group(1))

    if not fields.currency:
        # Only trust a bare 3-letter currency code when it sits directly
        # next to a number - a code found "anywhere" in noisy/OCR text is
        # too easy to false-positive on. Matched against `text` (real
        # newlines preserved), with the gap restricted to same-line
        # whitespace only (never \n) - `flat_text` joins every line with a
        # single space, so a bank account number ending one line ("USD
        # Account: 426088953022") reads as if it sat directly beside a
        # completely unrelated label starting the NEXT line ("CNY
        # Account: ...") once flattened, matching "426088953022 CNY" as
        # if it were a real amount+currency pair.
        m = re.search(r"\b([0-9][0-9,]*(?:\.[0-9]+)?)[ \t]*(PKR|USD|EUR|GBP|AED|CNY|JPY|SAR|CAD|CHF)\b", text, re.I) or \
            re.search(r"\b(PKR|USD|EUR|GBP|AED|CNY|JPY|SAR|CAD|CHF)[ \t]*[0-9][0-9,]*(?:\.[0-9]+)?\b", text, re.I)
        if m:
            fields.currency = next(g for g in m.groups() if g and not g[0].isdigit()).upper()
        elif not strict:
            m = re.search(r"\b(PKR|USD|EUR|GBP|AED|CNY|JPY|SAR|CAD|CHF)\b", flat_text, re.I)
            if m:
                fields.currency = m.group(1).upper()
            elif re.search(r"\bRupees?\b|\bRs\.?\s*[0-9]", flat_text, re.I):
                # A Pakistani invoice very commonly spells out "Rupees"/
                # "Rs." rather than the ISO code "PKR" - checked BEFORE the
                # bare-"$" guess below, since a real invoice can legitimately
                # show a "$" figure (e.g. the foreign-currency basis an
                # exchange rate was applied to) while the actual invoiced/
                # payable currency is PKR throughout ("AMOUNT RS. ...
                # FIFTY SIX THOUSAND TWO HUNDRED RUPEES ONLY").
                fields.currency = "PKR"
            elif re.search(r"\$\s*[0-9]", flat_text):
                # A bare "$" directly against an amount is an unambiguous
                # USD signal even with no "USD" text anywhere in the
                # document - common on US-issued invoices.
                fields.currency = "USD"

    if not fields.invoice_date:
        m = re.search(rf"(?:Invoice\s*Date|Date\s*of\s*Issue|Shipped\s*on\s*Board)\s*[:\-\s]?\s*{_DATE_VALUE_RE}", text, re.I)
        if m:
            fields.invoice_date = clean_str(m.group(1))
        else:
            # Bounded day/month (see _BOUNDED_DAY_RE) - without this, a
            # phone/fax number like "TEL: 81-6-6444-1203" gets misread as
            # day=81, month=6, year=6444, since a bare "\d{1,2}" doesn't
            # know the difference between a day and a country/area code.
            m = re.search(rf"\b({_BOUNDED_DAY_RE}[-/.](?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC|{_BOUNDED_MONTH_NUM_RE})[-/.]{_BOUNDED_YEAR_RE})\b", flat_text, re.I)
            if m:
                fields.invoice_date = clean_str(m.group(1))
            else:
                # A debit note/invoice's own issue date is often labelled
                # just "Date:" (bare) rather than "Invoice Date:", since the
                # document's own title already establishes what kind of
                # date it is. Excludes "Due Date:"/"Payment Due:" (a
                # DIFFERENT field) via negative lookbehind so this never
                # steals the due date instead. Not strict-gated - this
                # requires the SAME explicit "label immediately followed by
                # value" shape as every other kept-for-OCR check above, not
                # a loose bare-token guess. The colon/dash separator is
                # optional - a real invoice printed "Date 6-Aug-26" with
                # just a space, no punctuation at all, between the two.
                m = re.search(rf"(?<!Due\s)(?<!Payment\s)\bDate\s*[:\-]?\s*{_DATE_VALUE_RE}", text, re.I)
                if m:
                    fields.invoice_date = clean_str(m.group(1))

    if not fields.due_date:
        m = re.search(rf"(?:Due\s*Date|Payment\s*Due)\s*[:\-\s]?\s*{_DATE_VALUE_RE}", text, re.I)
        if m:
            fields.due_date = clean_str(m.group(1))

    if fields.exchange_rate is None:
        m = re.search(r"(?:Exchange\s*Rate|TT\s*Selling|EX[\s\-]?RATE)\s*[:\-]?\s*(?:PKR|USD|EUR|GBP|JPY|AED|CNY|SAR|CAD|CHF)?\s*([0-9]+(?:\.[0-9]+)?)", flat_text, re.I)
        if m:
            fields.exchange_rate = parse_numeric_amount(m.group(1))
        elif not strict and "rate" in filename.lower():
            m = re.search(r"USD\s*([0-9]{2,3}\.[0-9]+)", flat_text, re.I)
            if m:
                fields.exchange_rate = parse_numeric_amount(m.group(1))

    if not fields.mawb_mbl:
        # Bare "AWB" (no M/H prefix) is a real, common shorthand for the
        # Master AWB on freight-forwarder invoices that separately label
        # the house one "HAWB:" - tried last, after the more explicit
        # MBL/MAWB labels. \bAWB\b cannot match inside "HAWB" (no word
        # boundary before the "A" when preceded by the letter "H"), so this
        # is safe even when both labels appear in the same document.
        # Sea-freight documents label the master differently from air
        # freight: "M-B/L No." (hyphen/slash punctuated) on a debit note,
        # or "Sea Waybill No." on the waybill itself - neither matches the
        # air-freight-oriented "MBL"/"MAWB" patterns above without these.
        # [\s\-]* (not just \s*) between the label word and "No" -
        # printed AWB forms commonly hyphenate it ("HAWB-NO.", "MAWB-NO.")
        # with no space at all, which a whitespace-only \s* cannot match.
        fields.mawb_mbl = _find_labelled_id(
            text, lines,
            [r"M[-\s]?B[-/\s]?L\s*No", r"Sea\s*Waybill\s*No\.?\s*(?:\([^)]{1,20}\))?", r"Master\s*B[-/\s]?L",
             r"MBL[\s\-]*No", r"MAWB[\s\-]*No", r"\bMBL\b", r"\bMAWB\b",
             # "M.AWB:" (a dot between M and AWB) is a real, common
             # shipping-advice abbreviation, distinct from the dotless
             # "MAWB" above - tried before the bare "\bAWB\b" catch-all so
             # it never loses to whichever of M.AWB/H.AWB happens to
             # appear first in the text.
             r"M\.?\s*AWB", r"\bAWB\b"],
            exclude=["bill", "lading", "number", "index"],
        )
        if not fields.mawb_mbl and not strict:
            m = re.search(r"\b(\d{3}-\d{4}\s*\d{4}|\d{3}-\d{8})\b", flat_text)
            if m:
                fields.mawb_mbl = m.group(1).replace(" ", "")

    if not fields.hawb_hbl:
        fields.hawb_hbl = _find_labelled_id(text, lines, [r"Bill\s*of\s*Lading", r"HBL[\s\-]*No", r"HAWB[\s\-]*No", r"\bHBL\b", r"\bHAWB\b", r"H\.?\s*AWB"], exclude=["index", "number", "date", "job"])
        if not fields.hawb_hbl and not strict and lines:
            # Some HBL/AWB documents lead with the tracking number itself as
            # a bare, unlabelled first line (the number IS the document
            # title). Only accept a first line shaped like a real tracking
            # number (letters + 6-14 digits), never plain prose.
            first_line = lines[0].strip()
            if re.fullmatch(r"[A-Z]{2,6}\d{6,14}", first_line):
                fields.hawb_hbl = first_line

    if not fields.job_number:
        fields.job_number = _find_labelled_id(text, lines, [r"Job\s*No", r"Job\s*Number"], exclude=["invoice", "reference", "index"])

    if not fields.branch_location:
        m = re.search(r"\bBranch\s*Location\s*[:\-]\s*([A-Za-z][A-Za-z ]{2,30})|\bBranch\s*[:\-]\s*([A-Za-z][A-Za-z ]{2,30})", "\n".join(lines), re.I)
        if m:
            fields.branch_location = clean_str(m.group(1) or m.group(2))
        else:
            # No explicit "Branch"/"Branch Location" label - a shipping
            # document's "Destination" city is a real, city-level piece of
            # the same information (Oracle's branch_location is a combined
            # "Branch (Location)" string, and the verification comparator
            # already treats a plain city name as matching when it's
            # contained within that combined value - not a guess, a
            # literal substring relationship).
            #
            # Case is deliberately NOT restricted to Title Case: printed
            # AWB forms commonly render it "LAHORE" (all caps). The
            # separator is optional too - a boxed form often has no colon
            # at all, just "Airport of Destination" on one line and the
            # city alone on the next (since \s matches the newline
            # between them, this same pattern covers both layouts).
            # Real risk this guards against: a two-column layout can
            # flatten onto one line ("Destination: Karachi HAWB: ..."),
            # so any trailing word that is itself a field-label token
            # (HAWB, MAWB, invoice, etc.) gets stripped back off rather
            # than swallowed as if part of the city name.
            m = re.search(r"\bDestination\s*[:\-]?\s*([A-Za-z]{2,20}(?:\s+[A-Za-z]{2,20}){0,2})\b", "\n".join(lines))
            if m:
                cand = _strip_trailing_label_words(clean_str(m.group(1)))
                if cand:
                    fields.branch_location = cand
            if not fields.branch_location and not strict:
                # Still nothing - a known city's name, OR its short form
                # (an IATA airport code, e.g. "LHE" for Lahore, printed in
                # an ORG-DST/routing field), appearing ANYWHERE in the
                # document is accepted as branch/location evidence. Oracle's
                # branch_location names the requesting Pakistani branch
                # office, and the comparator already does substring
                # matching, so recovering just the city name from wherever
                # it appears is enough to confirm a real match - not a
                # guess, since it's a specific, verifiable city name.
                # strict-gated (OCR'd content only): a bare 3-letter code
                # match ANYWHERE in the text is exactly the "search
                # anywhere for a bare token" heuristic this module's own
                # docstring says to skip on OCR noise - unlike the labelled
                # "Destination:" match just above, which stays trusted even
                # in strict mode since it requires an explicit label.
                fields.branch_location = _find_city_anywhere(text)

    # Final cross-check, independent of which pass (table cell, word-
    # position, or regex) produced vendor_name: if it matches a line
    # immediately preceded by "BILL TO"/"SOLD TO"/etc, or immediately
    # followed by "Attn:"/"Attention:"/"C/O", it's the recipient of the
    # invoice (a mailing-address block), not the vendor issuing it -
    # regardless of which extraction path found it.
    if fields.vendor_name:
        known = _normalize_vendor_loose(fields.vendor_name)
        for i, line in enumerate(lines):
            if not _is_recipient_context(lines, i):
                continue
            candidate = _normalize_vendor_loose(line)
            if known and candidate and (known == candidate or known in candidate or candidate in known):
                fields.vendor_name = None
                break

    # A raw negotiation/correspondence thread (multiple quoted replies, a
    # rate discussed and revised several times) can mention MANY plausible-
    # looking "number CURRENCY" figures - superseded target asks, earlier
    # counter-quotes, the eventually-agreed rate - with no reliable way for
    # a generic label-based scan to tell which one is final (a real case:
    # "All in Charges: 125 USD" from an early internal ask wins over the
    # vendor's actual later confirmation, "USD 135 / SHPT", just because it
    # happens to appear first in the flattened text). Buying Rate
    # verification already has its own dedicated, message-order-aware logic
    # for extracting the real agreed rate from exactly this kind of
    # document - the generic invoice_amount/currency fields are unreliable
    # here and would only produce a false conflict against Oracle.
    if is_correspondence_thread(text):
        fields.invoice_amount = None
        fields.currency = None

    _apply_document_type_gating(fields)
    return fields


_ID_FIELDS_REQUIRING_DIGIT = {"mawb_mbl", "hawb_hbl", "job_number", "invoice_number"}


_KV_TARGET_CANONICALS = {
    "vendor_name", "invoice_number", "invoice_date", "due_date",
    "invoice_amount", "currency", "exchange_rate", "mawb_mbl",
    "hawb_hbl", "job_number",
}


def _accept_kv_value(results: dict, canonical: str, candidate: str) -> bool:
    if canonical in ("invoice_amount", "exchange_rate"):
        numeric = parse_numeric_amount(candidate)
        if numeric is None:
            return False
        results[canonical] = numeric
        return True
    # A real MAWB/HAWB/job/invoice number always contains a digit.
    # Without this, pdfplumber's table-grid heuristic can mistake a page
    # of dense multi-column legal boilerplate (an IATA AWB's printed
    # Conditions of Contract) for a real table, and a stray cell
    # fuzzy-matching a field label then captures the next cell's prose
    # ("was used,") as if it were the value.
    if canonical in _ID_FIELDS_REQUIRING_DIGIT and not any(ch.isdigit() for ch in candidate):
        return False
    results[canonical] = candidate
    return True


def _extract_kv_pairs_from_tables(tables: List[List[List[Optional[str]]]]) -> dict:
    """Scans table rows for a label cell immediately followed by a value
    cell in the same row (common in invoice/debit-note key:value tables),
    OR a genuine multi-column header row whose values sit one row below,
    in the same column (common in itemized charges tables)."""
    results: dict = {}
    for table in tables:
        for row_idx, row in enumerate(table):
            # A row where 2+ cells each look like a distinct column header
            # (e.g. "Currency | Symbol | TT Selling | TT Buying") is itself
            # a header row, not a label:value pair. A real charges table
            # often has SEVERAL column headers we don't track at all
            # ("NO.", "QTY", "UNIT", "PRICE", "REMARK") alongside just ONE
            # we do ("AMOUNT") - only ever scoring 1 canonical match even
            # though it's just as much a header row - so a genuine
            # multi-cell (3+) row where NONE of the cells contain a digit
            # counts too (a real header is always text-only; a real DATA
            # row - the thing a 2-cell "Vendor Name | ACME Corp" label:
            # value pair is NOT, hence the 3+ cell requirement - always
            # has at least one number in it). Either way, its values live
            # ONE ROW DOWN, in the SAME column - not anywhere on the
            # header's own row - so read each recognized header against
            # the row immediately below instead of scanning sideways for
            # a same-row value.
            header_like_cells = sum(1 for c in row if match_header(c, threshold=80) is not None)
            non_empty_cells = [c for c in row if c and str(c).strip()]
            looks_like_header_row = header_like_cells >= 2 or (
                header_like_cells >= 1
                and len(non_empty_cells) >= 3
                and not any(re.search(r"\d", str(c)) for c in non_empty_cells)
            )
            if looks_like_header_row:
                if row_idx + 1 < len(table):
                    below_row = table[row_idx + 1]
                    for idx, cell in enumerate(row):
                        canonical = match_header(cell, threshold=88)
                        if not canonical or canonical not in _KV_TARGET_CANONICALS or canonical in results:
                            continue
                        if idx >= len(below_row):
                            continue
                        raw_below = below_row[idx]
                        candidate = clean_str(raw_below)
                        # The cell directly below an "AMOUNT" header can be
                        # a MULTI-LINE list of individual line-item amounts
                        # ("37,935\n8,992") rather than the grand total - a
                        # real case where the actual total sits in a LATER
                        # row instead (its own amount-in-words row further
                        # down), not immediately below the header. Only for
                        # invoice_amount (the field this misreads a partial
                        # line item for): prefers the LAST later row that
                        # still has a value in this column, since a total
                        # always follows the line items it sums. Checked on
                        # the RAW cell (before clean_str, which already
                        # collapses the newline to a space).
                        if canonical == "invoice_amount" and raw_below and "\n" in str(raw_below):
                            for later_row in reversed(table[row_idx + 2:]):
                                if idx < len(later_row):
                                    later_candidate = clean_str(later_row[idx])
                                    if later_candidate and match_header(later_candidate, threshold=85) is None:
                                        candidate = later_candidate
                                        break
                        if candidate and match_header(candidate, threshold=85) is None:
                            _accept_kv_value(results, canonical, candidate)
                continue

            for idx, cell in enumerate(row):
                canonical = match_header(cell, threshold=88)
                if not canonical or canonical not in _KV_TARGET_CANONICALS:
                    continue
                if canonical in results:
                    continue

                # value is the next non-empty cell in the SAME row - but
                # skip a "value" that is itself another column header
                # (this row is a header row, e.g. Currency | Symbol | TT
                # Selling | ...).
                for value_cell in row[idx + 1:]:
                    candidate = clean_str(value_cell)
                    if not candidate or match_header(candidate, threshold=85) is not None:
                        continue
                    # pdfplumber's automatic table-grid detection can split
                    # ONE multi-word label across several cells ("Invoice" |
                    # "number:" | "2607889") - if this "value" cell, appended
                    # to the label cell, ALSO reads as the same field's
                    # label ("Invoice" + "number:" = "Invoice number:"),
                    # it's a label continuation, not the value; keep looking.
                    if match_header(f"{cell} {candidate}", threshold=88) == canonical:
                        continue
                    if _accept_kv_value(results, canonical, candidate):
                        break

                # A genuine column-header cell that's the very LAST cell
                # in its own row, with no same-row value to its right at
                # all AND fewer than 2 total header-like cells in the row
                # (so the branch above didn't already handle it) - same
                # "value is one row down" rule, single-header-cell case.
                if canonical not in results and idx == len(row) - 1 and row_idx + 1 < len(table):
                    below_row = table[row_idx + 1]
                    if idx < len(below_row):
                        raw_below = below_row[idx]
                        candidate = clean_str(raw_below)
                        # Same "multi-line cell of individual line items,
                        # not the grand total" case as above (see the
                        # other header-row branch) - a single-header-cell
                        # row hits this same pitfall just as often.
                        if canonical == "invoice_amount" and raw_below and "\n" in str(raw_below):
                            for later_row in reversed(table[row_idx + 2:]):
                                if idx < len(later_row):
                                    later_candidate = clean_str(later_row[idx])
                                    if later_candidate and match_header(later_candidate, threshold=85) is None:
                                        candidate = later_candidate
                                        break
                        if candidate and match_header(candidate, threshold=85) is None:
                            _accept_kv_value(results, canonical, candidate)
    return results


# Fields that are not meaningful for certain document types and should
# never be reported even if a stray regex/table match produced a value -
# e.g. a bank exchange-rate circular has no single "invoice amount".
_IRRELEVANT_FIELDS_BY_TYPE = {
    # A multi-currency bank rate sheet is a lookup table, not a document
    # with one "currency" or "vendor" - only its rate figures are usable.
    "exchange_rate_sheet": ["vendor_name", "invoice_number", "invoice_amount", "currency", "mawb_mbl", "hawb_hbl", "job_number"],
    "packing_list": ["invoice_amount", "exchange_rate", "mawb_mbl", "hawb_hbl"],
    "delivery_order": ["invoice_amount", "exchange_rate"],
    # A House AWB's "Shipper" is the actual cargo consignor/exporter, not
    # the freight forwarder being paid (Oracle's "Vendor Name") - those are
    # routinely different companies. A Master AWB, by contrast, is commonly
    # issued with the forwarder itself as shipper of record, so it is NOT
    # gated here. Without this, a House AWB's unrelated shipper name gets
    # treated as competing vendor evidence and creates a false conflict.
    "house_airway_bill": ["vendor_name", "currency", "invoice_amount"],
    "house_bill_of_lading": ["vendor_name", "currency", "invoice_amount"],
    # A Master AWB/BL's "Currency"/"Total" is the AIRLINE's OWN charge to
    # the forwarder for that leg of carriage - a genuinely different
    # amount, and often a genuinely different currency, from what the
    # forwarder invoices the actual customer (Oracle's Amount/Currency).
    # Real example: a Master AWB billed in TWD (Taiwan) alongside a debit
    # note correctly billed in USD - both are real, neither is wrong, but
    # only the debit note's figure is what Oracle's payment means.
    "master_airway_bill": ["currency", "invoice_amount"],
    "master_bill_of_lading": ["currency", "invoice_amount"],
}


# Pakistani cities Oracle's branch_location actually names (every real
# case seen so far), each with its common short form - almost always the
# IATA airport code, since that's how a city is abbreviated in the
# ORG-DST/routing fields of the freight documents this system compares
# against. Ordered so a longer/more specific city name is tried before a
# shorter one that could be a substring of it.
_CITY_ALIASES = [
    ("Karachi", ["karachi", "khi"]),
    ("Lahore", ["lahore", "lhe"]),
    ("Islamabad", ["islamabad", "isb"]),
    ("Faisalabad", ["faisalabad", "fsd"]),
    ("Multan", ["multan", "mux"]),
    ("Peshawar", ["peshawar", "pew"]),
    ("Sialkot", ["sialkot", "skt"]),
    ("Quetta", ["quetta", "uet"]),
    ("Gwadar", ["gwadar", "gwd"]),
]


_ADDRESS_LINE_RE = re.compile(r"\b(?:office|floor|street|road|building|plaza|tower|colony|chowk)\b|#\s*\d|,.*,", re.I)
_SIGNATURE_BLOCK_RE = re.compile(r"\b(?:cell|mobile|tel|fax|e-?mail)\s*[:\-]|www\.", re.I)


def _find_city_anywhere(text: str) -> Optional[str]:
    """Finds the first known city name (or its short/airport-code form)
    ANYWHERE in the document text, returning the full city name. Whole
    documents differ in how a destination gets written - some label it
    clearly, many others only mention it inline in a routing field or an
    address - so this is a deliberately permissive last resort rather
    than a specifically-labelled lookup.

    Skips a match whose own line looks like a postal address ("Office #
    320,3rd Floor Century Tower Kalma chowk ,Gulberg-II, Lahore.") - a
    vendor's own letterhead address is always the very FIRST thing on
    their invoice, so without this exclusion it systematically wins as
    the "earliest" match and gets mistaken for Oracle's branch_location
    (which names the internal requesting office, not the vendor's own
    registered address - a real, structural false positive, not a rare
    fluke, since a letterhead precedes everything else on the page).

    Also skips a match sitting inside an email SIGNATURE block (a real
    case: a negotiation thread's every reply ends with "Cell: ...\\nE-
    Mail: ...\\nOffice#320,...\\nLahore Pakistan\\nwww...." - the city
    itself sits on its own bare line with none of the address keywords
    above, but the "Cell:"/"E-Mail:"/"www." lines immediately around it
    give the whole block away just as reliably) - checked within a small
    window of surrounding lines, not just the matched line itself."""
    lines_ = text.split("\n")
    line_starts = []
    pos_acc = 0
    for ln in lines_:
        line_starts.append(pos_acc)
        pos_acc += len(ln) + 1

    candidates: List[tuple] = []
    for city, aliases in _CITY_ALIASES:
        for alias in aliases:
            for m in re.finditer(rf"\b{re.escape(alias)}\b", text, re.I):
                candidates.append((m.start(), city))
    candidates.sort(key=lambda c: c[0])

    for pos, city in candidates:
        line_idx = 0
        for i, start in enumerate(line_starts):
            if start > pos:
                break
            line_idx = i
        line = lines_[line_idx]
        # Asymmetric window: a signature's "Cell:"/"E-Mail:" lines sit
        # ABOVE the address/city lines, several lines earlier (company
        # name, then Cell:, then E-Mail:, THEN the address block) - a
        # symmetric +-2 window misses them in a real 6-line signature.
        window = lines_[max(0, line_idx - 5): line_idx + 2]
        if _ADDRESS_LINE_RE.search(line):
            continue
        if any(_SIGNATURE_BLOCK_RE.search(w) for w in window):
            continue
        return city
    return None


def _apply_document_type_gating(fields: ExtractedFields) -> None:
    for field_name in _IRRELEVANT_FIELDS_BY_TYPE.get(fields.document_type or "", []):
        setattr(fields, field_name, None)


_LABEL_BLEED_WORDS = {"hawb", "mawb", "mbl", "hbl", "awb", "invoice", "date", "currency", "amount", "job", "number", "rate", "no"}


def _strip_trailing_label_words(candidate: Optional[str]) -> Optional[str]:
    """Truncates at the FIRST word that is itself a field-label token
    (e.g. "Karachi HAWB" -> "Karachi") - guards a loosely-bounded
    name/city capture against swallowing a DIFFERENT field's label (or
    its value) when \\s crossing a newline reaches past the real value
    into the next box on a form. Checking only the LAST word isn't
    enough: "LAHORE Currency TWD" has its stop-word ("Currency") in the
    MIDDLE, with a currency code - not itself a label word - trailing
    after it."""
    if not candidate:
        return None
    kept: List[str] = []
    for word in candidate.split():
        if re.sub(r"[^a-z]", "", word.lower()) in _LABEL_BLEED_WORDS:
            break
        kept.append(word)
    return " ".join(kept) if kept else None


# A generic document-heading/label word that a keyword-triggered line
# ("SHIPPING ADVICE & CHARGE INFORMATION") can contain alongside a real
# vendor keyword ("shipping") while still being a heading, not a company
# name - no real company's legal name is built from words like these.
_HEADING_NOISE_WORDS = {
    "advice", "information", "instructions", "details", "notice", "statement",
    "declaration", "certificate", "confirmation", "acknowledgement", "summary", "memo",
    "dear",
}

# Standardized shipping-industry freight-terms vocabulary ("OCEAN FREIGHT
# PREPAID", "FREIGHT COLLECT", ...) - printed on essentially every real bill
# of lading/waybill, always in caps, and satisfying the ">=2 cased words"
# company-name shape check purely by coincidence. A candidate made up
# ENTIRELY of these words (no other distinguishing word at all) can never be
# a real company name, so it's rejected regardless of which path found it.
_FREIGHT_TERMS_ONLY_WORDS = {"ocean", "air", "sea", "land", "freight", "prepaid", "collect", "charges", "charge", "payable", "due"}


def _looks_like_company_name_line(line: str) -> bool:
    """Rejects lines that merely CONTAIN a vendor keyword but are clearly
    not a standalone company-name line (URLs, registration/capital
    statements, lines dominated by digits, document-heading phrases)."""
    if "www." in line.lower() or "@" in line:
        return False
    if re.search(r"\d{4,}", line):
        return False
    if len(line) > 60:
        return False
    words_lower = set(re.findall(r"[a-z]+", line.lower()))
    if words_lower & _HEADING_NOISE_WORDS:
        return False
    return True


_LEGAL_SUFFIX_RE = re.compile(
    r"\b(?:B\.?V\.?|N\.?V\.?|S\.?A\.?|S\.?p\.?A\.?|LLC|L\.L\.C\.?|Ltd\.?|PLC|GmbH|Inc\.?|Corp\.?|Pvt\.?\s*Ltd\.?)\b\.?",
    re.I,
)

# A recipient/customer block is marked either by a label immediately
# BEFORE it ("BILL TO", "SOLD TO") or immediately AFTER it ("Attn:") -
# real documents use both conventions.
_RECIPIENT_LABEL_RE = re.compile(r"^(?:Bill\s*To|Ship\s*To|Sold\s*To|Invoice\s*To|Deliver\s*To|To)\b", re.I)


def _truncate_at_legal_suffix(candidate: str) -> str:
    """A two-column PDF layout (e.g. Shipper/Consignee boxes side by side
    on an AWB) can flatten into ONE text line, silently appending the
    neighboring column's company name after this one's. A genuine single
    company name normally ends at its own legal suffix, so if capitalized
    text survives past the FIRST one found, that surviving text is almost
    certainly bleed from an adjacent column - truncate there rather than
    return a merged, wrong value. Names with no legal suffix at all (e.g.
    "SEA HAWK SHIPPING LINE") are untouched."""
    m = _LEGAL_SUFFIX_RE.search(candidate)
    if not m:
        return candidate
    trailing = candidate[m.end():].strip(" ,;")
    if trailing and re.match(r"^[A-Z]", trailing):
        return candidate[:m.end()].strip()
    return candidate


_DOCUMENT_TITLE_WORDS = {
    "airwaybill", "billoflading", "debitnote", "creditnote", "taxinvoice",
    "commercialinvoice", "packinglist", "deliveryorder", "seawaybill",
    "notnegotiable", "nonnegotiable", "multimodaltransportdocument",
    "shippinginstructions", "manifest", "original", "duplicate", "copy",
}


def _looks_like_bare_company_name(line: str) -> bool:
    """A company name has SOME structural signal even with no
    logistics-domain keyword in it (e.g. "Grand Trading Co." has none of
    "logistics"/"freight"/"cargo"/etc): a legal-entity suffix, or at
    least two consistently-capitalized words (Title Case or ALL CAPS).
    Rejects generic document-title lines ("Air Waybill", "Debit Note")
    that are just as likely to be the very first line on the page but
    are never themselves a company name."""
    normalized = re.sub(r"[^a-z]", "", line.lower())
    if normalized in _DOCUMENT_TITLE_WORDS:
        return False
    words = [w for w in line.strip().split() if re.match(r"^[A-Za-z][A-Za-z.'-]*$", w)]
    if words and all(re.sub(r"[^a-z]", "", w.lower()) in _FREIGHT_TERMS_ONLY_WORDS for w in words):
        return False
    if _LEGAL_SUFFIX_RE.search(line):
        return True
    if len(words) < 2:
        return False

    def _cased(w: str) -> bool:
        # A 1-2 letter ALL-CAPS word ("DN", "PO", "SO", "CC") is common
        # everyday business shorthand that can appear in an ORDINARY
        # sentence, not company-name evidence - a real case had "Please
        # find the attached DN" (an email's own opening line) satisfy
        # this check purely because "Please" (Title Case) + "DN" (caps)
        # coincidentally hit the 2-cased-word threshold. A real company
        # abbreviation is virtually always 3+ letters ("DHL", "GmbH").
        if w.isupper():
            return len(w) >= 3
        return w[0].isupper() and w[1:].islower()

    return sum(1 for w in words if _cased(w)) >= 2


_CUSTOMER_LABEL_RE = re.compile(r"^Customer\b", re.I)


def _is_recipient_context(lines: List[str], idx: int) -> bool:
    """True if the line at idx is a recipient/customer mailing-address
    block, not the document issuer's own identity - marked by "BILL
    TO"/"SOLD TO"/bare "TO"/etc EITHER directly prefixing this same line
    ("TO :MOMENTUM LOGISTICS...", common on debit notes) or within 2
    lines above it (a document-title heading like "DEBIT NOTE" can sit
    between the label and the name in a two-column layout), or by
    "Attn:"/"Attention:"/"C/O" immediately below, or by a "Customer
    ID"/"Customer Name" label within the next few lines (a real invoice
    layout can print the customer's name and address right at the very
    top, above even the invoice number, with NO "Bill To" heading at all
    - "Customer ID: MOMENLOGPK" a couple of lines below it is the only
    signal that block is the customer, not the issuer). Shared by every
    vendor-name candidate path so a customer name can't slip through via
    one path just because it's guarded in another."""
    if _RECIPIENT_LABEL_RE.match(lines[idx].strip()):
        return True
    if idx + 1 < len(lines) and re.match(r"^(?:Attn|Attention|C/O)\b", lines[idx + 1].strip(), re.I):
        return True
    if any(_RECIPIENT_LABEL_RE.match(lines[idx - back].strip()) for back in (1, 2) if idx - back >= 0):
        return True
    if any(_CUSTOMER_LABEL_RE.match(lines[idx + fwd].strip()) for fwd in (1, 2, 3) if idx + fwd < len(lines)):
        return True
    return False


_CHARGE_LINE_CURRENCY_RE = re.compile(r"\b(?:PKR|USD|EUR|GBP|AED|CNY|RMB|JPY|SAR|CAD|CHF)\b", re.I)

# A beneficiary/bank-transfer block's own short label ("Bank", "A/C",
# "Account") plus its alphanumeric code (a SWIFT/BIC code, an account
# number - no spaces, so it reads as ONE token) sits in a separate LEFT
# column from the actual company name in an "Address:" column beside it -
# a real 2-column layout that flattens onto one line ("Bank
# SWIFTONEBBDDH003 SEKO FREIGHT FORWARDING (BANGLADESH) CO LTD").
_LEADING_CODE_PREFIX_LABELS = {"bank", "a/c", "ac", "acc", "account", "ref", "swift", "iban"}


def _strip_leading_code_prefix(line: str) -> str:
    """Strips a leading run of short banking-label words and/or
    digit-containing tokens from the front of `line` - the same 2-column
    bleed _truncate_at_legal_suffix already handles at the END of a line
    (a neighbouring column's company name appended after this one's), but
    at the START instead: an unrelated bank code glued in FRONT of the
    real company name. Only ever changes anything when there's actually a
    digit to strip past; a normal line without one is returned untouched."""
    tokens = line.split()
    i = 0
    while i < len(tokens):
        t_clean = tokens[i].strip(":-").lower()
        if t_clean in _LEADING_CODE_PREFIX_LABELS or re.search(r"\d", tokens[i]):
            i += 1
            continue
        break
    return " ".join(tokens[i:]) if i > 0 else line


def _keyword_vendor_candidate(lines: List[str], idx: int, reject_digits: bool = False) -> Optional[str]:
    """The full keyword-based vendor check applied to ONE line: recipient/
    "Issued by" exclusion, trigger-keyword match, boilerplate cleanup,
    legal-suffix truncation. Factored out so both the trusted top-5-line
    scan and the whole-document fallback share identical safety checks.

    A line naming a currency code is always rejected, even within the
    trusted top-5-line window: a company name is never printed on the
    same line as a currency code, but a charge/line-item row often is
    ("01 AIR FREIGHT JPY 43,765") - and unlike a blanket "any digit"
    check, this doesn't also reject a real company name that happens to
    contain a digit ("AIR 7 SEAS Transport Logistics Inc").

    reject_digits is for the whole-document fallback specifically: past
    the top-5-line window, a line containing a keyword is just as likely
    to be a CHARGE LINE ("AIR FREIGHT USD 120.11", "OCEAN FREIGHT
    PREPAID") as the vendor's own signature block ("GRAND FORWARDING
    LTD.") - a genuine company name never contains a digit, so this
    rejects charge lines without needing to enumerate every possible
    charge-description wording."""
    line = lines[idx]
    if reject_digits and re.search(r"\d", line):
        # Try recovering a real company name from behind a bled-in bank
        # code before giving up on this line entirely - see
        # _strip_leading_code_prefix. Only worth attempting in the
        # reject_digits (whole-document) context; the trusted top-5-line
        # window never needs this and stays exactly as strict as before.
        line = _strip_leading_code_prefix(line)
    if not _looks_like_company_name_line(line):
        return None
    if _CHARGE_LINE_CURRENCY_RE.search(line):
        return None
    if reject_digits and re.search(r"\d", line):
        return None
    if _is_recipient_context(lines, idx):
        return None
    # A line immediately preceded by "Issued by" is an Air Waybill's OWN
    # issuing carrier/airline (e.g. "Issued by / TURKISH AIRLINES INC."),
    # not the vendor being paid - those are different parties (the
    # airline operates the flight; the freight forwarder is who invoices
    # Oracle). This sits prominently near the top of every AWB, and
    # "airlines" is itself one of the trigger keywords below - without
    # this check the carrier's name would be confidently returned.
    if idx > 0 and re.match(r"^Issued\s*by\b", lines[idx - 1].strip(), re.I):
        return None
    # Strip a leading "Vendor:"/"Company:"-style label so the keyword
    # check below judges the actual company name, not the label text.
    label_match = re.match(r"^[A-Za-z][A-Za-z\s]{2,20}[:\-]\s*(.+)$", line)
    candidate_line = label_match.group(1).strip() if label_match else line
    if (
        any(kw in candidate_line.lower() for kw in ["shipping", "logistics", "trans power", "express", "freight", "forwarding", "airlines", "arkas", "saina", "cargo"])
        # The keyword check above is a bare substring match, so an ordinary
        # sentence that merely MENTIONS one of these words ("Please note
        # below freight.", a short informal rate-quote email) triggers it
        # just as readily as a real company name ("XYZ Freight Forwarding
        # LLC") would. A genuine company name is properly capitalized (a
        # legal suffix, or 2+ Title-Case/ALL-CAPS words) - an ordinary
        # sentence is not, since only its first word is capitalized as a
        # sentence-starter. Real case: BUYING.msg's freight-rate note ("Please
        # note below freight.") was wrongly returned as the vendor name.
        and _looks_like_bare_company_name(candidate_line)
    ):
        # "LTD"/"PVT" are deliberately NOT in this boilerplate list - they
        # are real legal suffixes ("MULTITRANS, LTD.", "... (PVT) LIMITED")
        # that _truncate_at_legal_suffix below already handles correctly
        # (keeps the suffix, truncates only what comes AFTER it); cutting
        # them here first would strip a genuine company name's own ending.
        cleaned_vendor = re.sub(r"\s+(?:OFFICE|TEL|EMAIL|NTN|TAX|92 CC).*$", "", candidate_line, flags=re.I).strip()
        cleaned_vendor = _truncate_at_legal_suffix(cleaned_vendor)
        if not is_garbage_value(cleaned_vendor) and len(cleaned_vendor) > 3:
            return cleaned_vendor
    return None


def _find_vendor(lines: List[str], flat_text: str, strict: bool = False) -> Optional[str]:
    # Real newline boundaries (not the space-joined flat_text) so a match
    # can never bleed from one line's value into the next line's label.
    newline_text = "\n".join(lines)

    for idx in range(min(5, len(lines))):
        cand = _keyword_vendor_candidate(lines, idx)
        if cand:
            return cand

    if not strict:
        # No match in the confident top-of-document window. The vendor's
        # own name commonly reappears elsewhere in the same document too
        # - most reliably near its own signature block ("GRAND FORWARDING
        # LTD. / Authorized Signature"): a company signing its own
        # document is unambiguously itself, never the customer. Scanning
        # the REST of the document under the exact same safety checks
        # recovers this when OCR noise, a logo, or an unusual layout
        # pushes the real letterhead text out of the top-5-line window.
        for idx in range(5, len(lines)):
            cand = _keyword_vendor_candidate(lines, idx, reject_digits=True)
            if cand:
                return cand

    # No keyword-matched candidate anywhere. A company's own
    # letterhead is very commonly the FIRST line of a document even when
    # its name has no recognizable logistics-domain word at all (e.g.
    # "Grand Trading Co." has none of "logistics"/"freight"/"cargo") -
    # position at the very top of the page is itself a real signal, so
    # trust it here, narrowed to just the first 2 lines (higher position
    # = higher confidence) and still gated by every existing safety
    # check (recipient context, "Issued by", not a bare document title).
    for idx in range(min(2, len(lines))):
        line = lines[idx]
        # A cramped layout can pack the company name, its address, AND an
        # invoice number onto one physical line with no real line break
        # between them ("Linkinpartner Europe GmbH· Hammerbrookstr. 90 ·
        # 20097 Hamburg Invoice No.: 239543") - the postal code and
        # invoice number alone would fail the digit-heavy-line guard
        # below even though the company name itself is perfectly clean.
        # A legal suffix is the natural end of a real company name, so
        # when one is found, only the text up through it is checked -
        # the address/invoice-number tail after it is irrelevant to
        # whether THIS is a company name.
        suffix_match = _LEGAL_SUFFIX_RE.search(line)
        if suffix_match:
            line = line[:suffix_match.end()]
        if not _looks_like_company_name_line(line):
            continue
        if _is_recipient_context(lines, idx):
            continue
        if idx > 0 and re.match(r"^Issued\s*by\b", lines[idx - 1].strip(), re.I):
            continue
        label_match = re.match(r"^[A-Za-z][A-Za-z\s]{2,20}[:\-]\s*(.+)$", line)
        candidate_line = label_match.group(1).strip() if label_match else line
        if _looks_like_bare_company_name(candidate_line):
            # "LTD"/"PVT" are deliberately NOT in this boilerplate list - see
            # the matching comment above in _keyword_vendor_candidate.
            cleaned_vendor = re.sub(r"\s+(?:OFFICE|TEL|EMAIL|NTN|TAX|92 CC).*$", "", candidate_line, flags=re.I).strip()
            cleaned_vendor = _truncate_at_legal_suffix(cleaned_vendor)
            if not is_garbage_value(cleaned_vendor) and len(cleaned_vendor) > 3:
                return cleaned_vendor

    if not strict:
        m = re.search(r"(?:Job\s+Invoice|Invoice|Debit\s+Note)\s*\n\s*([A-Z][A-Z0-9 &.,()'-]{4,60})", newline_text, re.I)
        if m:
            cand = clean_str(m.group(1))
            match_line_idx = newline_text[:m.start(1)].count("\n")
            # "Invoice"/"Debit Note" is often just a page title, not
            # immediately followed by the vendor's own name - real
            # examples: an LFS invoice has a standalone "Invoice" heading
            # followed by "Customer number: 05844" (administrative, not a
            # company), and a Green Cargo debit note has "BILL TO" /
            # "DEBIT NOTE" / "MOMENTUM LOGISTICS..." (the customer, found
            # via this exact regex if the recipient-context check below
            # weren't applied here too).
            if (
                cand
                and not re.match(r"^(?:customer|account|reference|invoice|bill|ship|date|page|order|purchase)\b", cand, re.I)
                and not _is_recipient_context(lines, match_line_idx)
            ):
                return cand

    m = re.search(r"(?:Vendor\s*Name|Vendor|Supplier)\s*[:\-]\s*([A-Za-z0-9 &.,()'-]{4,60})", newline_text, re.I)
    if m:
        return clean_str(m.group(1))

    if not strict:
        # A "Banking Details / Account Name" block, common on debit notes
        # and invoices, names whoever the payment is actually going TO -
        # by definition the vendor, and a genuinely low-ambiguity signal
        # (unlike "Shipper", it can't refer to some other party in the
        # shipment). Real example: a Green Cargo debit note's letterhead
        # logo isn't extractable plain text at all, but its own "ACCOUNT
        # NAME : GREEN CARGO SERVICES COMPANY LIMITED" is.
        m = re.search(r"(?:Account\s*Name|Beneficiary\s*Name|A/?C\s*Name)\s*[:\-]\s*([A-Za-z0-9 &.,()'-]{4,60})", newline_text, re.I)
        if m:
            return clean_str(m.group(1))

    # Deliberately no "Shipper:"/"Carrier:" fallback here: on an invoice,
    # "Shipper" routinely names a THIRD party (the physical exporter of
    # that shipment), not the vendor being paid - confirmed on a real
    # invoice where "Shipper: Terberg Benschop B.V." named a different
    # company entirely from the actual issuing vendor. Safer to leave
    # vendor_name unset here than confidently return the wrong company.
    return None


def _find_labelled_id(text: str, lines: List[str], label_patterns: List[str], exclude: List[str]) -> Optional[str]:
    """Finds an ID value that follows a label either on the same line
    (after an explicit separator) or alone on the very next line - the
    layout commonly used by HBL/MBL/MAWB/HAWB documents.

    A real MAWB/HAWB/job number always contains at least one digit - the
    capture requires one via lookahead. Without this, a bare label like
    "AWB" (needed since some invoices label the master AWB that way with
    no "M" prefix) can match its OWN document's dense boilerplate legal
    text instead of a real field ("...air waybill was used, or to the
    first Carrier..." on an IATA AWB's printed Conditions of Contract),
    capturing prose like "was used," as if it were the ID itself."""
    for label in label_patterns:
        m = re.search(rf"(?:{label})\.?\s*[:\-]?\s*((?=[A-Za-z0-9\-]*\d)[A-Za-z0-9\-]{{5,40}})", text, re.I)
        if m:
            cand = clean_str(m.group(1))
            if cand and cand.lower() not in exclude:
                return cand

    for label in label_patterns:
        label_re = re.compile(label, re.I)
        for i, line in enumerate(lines[:-1]):
            if label_re.search(line) and len(line) < 40:
                next_line = lines[i + 1].strip()
                if re.fullmatch(r"[A-Za-z0-9\-]{5,30}", next_line):
                    cand = clean_str(next_line)
                    if cand and cand.lower() not in exclude:
                        return cand
                # A table header line ("HAWB NO DESCRIPTION DEBIT CREDIT")
                # followed by its data row, but with no real column
                # gridlines in the source PDF - the whole data row reads
                # as one flattened line with the OTHER columns' values
                # glued on after it ("GFT-8173802 LHE 1CTN 13.0KGS USD
                # 120.11"), so the strict whole-line fullmatch above never
                # matches. The ID itself is always the row's own FIRST
                # token (no real HAWB/MAWB/job number ever contains a
                # space) - takes just that, leaving the rest of the row
                # (destination code, weight, amount) alone.
                first_token = next_line.split(" ", 1)[0] if next_line else ""
                if re.fullmatch(r"(?=[A-Za-z0-9\-]*\d)[A-Za-z0-9\-]{5,30}", first_token):
                    cand = clean_str(first_token)
                    if cand and cand.lower() not in exclude:
                        return cand
    return None
