"""PDF text/table/word-position extraction with automatic per-page OCR
fallback.

Strategy (never OCR a page that already has usable selectable text):
  1. Pull selectable text, table structure, and word coordinates for every
     page in ONE pdfplumber session (see `analyze_pdf`) - opening the file
     three separate times per document (once each for text/tables/word-
     position) was both wasteful and, under load with multiple documents
     per request, a source of native-library instability.
  2. For any page whose selectable text is too short to be real content,
     render that page at high DPI with PyMuPDF and OCR it with Tesseract.
  3. Table structure (needed for table-aware Oracle extraction) tries a
     lines-based strategy first, then a whitespace/text-based strategy for
     PDFs with no detectable gridlines.
"""
import io
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Union

import fitz  # PyMuPDF
import pdfplumber
import pytesseract
from PIL import Image

from app.services.text_utils import clean_str, match_header, parse_numeric_amount

# A real invoice/AWB/debit note page always has well over this many
# characters of substantive content (vendor name, address, amounts,
# dates...). A page with only a handful of characters in its native text
# layer is a scanned image whose text layer is just a stray watermark or
# stamp fragment - it still genuinely needs OCR to recover the real
# content, even though that fragment alone clears a lower bar. Verified
# against a real case: a scanned debit note's native layer was exactly
# "01 AIR FREIGHT JPY 43,765" (26 chars) while OCR recovered the entire
# 1000+ character document underneath it.
MIN_CHARS_PER_PAGE = 40
OCR_RENDER_ZOOM = 3.0  # ~216 DPI at zoom 3x on a 72dpi base
LOW_CONFIDENCE_THRESHOLD = 45.0


def _configure_tesseract() -> None:
    if shutil.which("tesseract"):
        return
    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            pytesseract.pytesseract.tesseract_cmd = candidate
            return


_configure_tesseract()


@dataclass
class PageResult:
    page_number: int
    text: str
    used_ocr: bool
    ocr_confidence: Optional[float] = None


@dataclass
class ExtractionResult:
    text: str
    has_text: bool
    used_ocr: bool
    ocr_low_confidence: bool
    pages: List[PageResult] = field(default_factory=list)
    error: Optional[str] = None


TableType = List[List[Optional[str]]]


class DocumentAnalysis(NamedTuple):
    extraction: ExtractionResult
    tables: List[TableType]
    positional_pairs: Dict[str, Union[str, float]]


def _ocr_page_image(image: Image.Image) -> tuple[str, Optional[float]]:
    """OCRs one rendered PDF page. Reconstructs real line breaks from
    Tesseract's own (block, paragraph, line) grouping instead of joining
    every word on the page into one giant space-separated blob - without
    this, a scanned page's text has no line structure at all, which
    silently breaks every line-based heuristic downstream (vendor-name
    extraction, "value on the line below this label", etc.) even though
    the OCR itself read the page correctly. The standalone-screenshot OCR
    path (_ocr_image_full) already preserves real structure via word
    bounding boxes; this brings scanned PDF pages to the same standard."""
    try:
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractNotFoundError:
        return "", None
    except Exception:
        text = ""
        try:
            text = pytesseract.image_to_string(image)
        except Exception:
            text = ""
        return text.strip(), None

    lines: List[str] = []
    current_line_words: List[str] = []
    current_line_key = None
    confidences = []
    n = len(data.get("text", []))
    block_nums = data.get("block_num", [0] * n)
    par_nums = data.get("par_num", [0] * n)
    line_nums = data.get("line_num", [0] * n)
    for i in range(n):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        try:
            conf_val = float(data["conf"][i])
        except (TypeError, ValueError):
            conf_val = -1.0
        if conf_val >= 0:
            confidences.append(conf_val)
        line_key = (block_nums[i], par_nums[i], line_nums[i])
        if line_key != current_line_key and current_line_words:
            lines.append(" ".join(current_line_words))
            current_line_words = []
        current_line_key = line_key
        current_line_words.append(word)
    if current_line_words:
        lines.append(" ".join(current_line_words))

    text = "\n".join(lines).strip()
    mean_conf = sum(confidences) / len(confidences) if confidences else None
    return text, mean_conf


_OCR_MIN_WIDTH = 2000


def _preprocess_for_ocr(image: Image.Image) -> Image.Image:
    """Upscales a low-resolution screenshot before OCR. Verified against
    the existing test fixtures: plain grayscale conversion is neutral
    (doesn't change output on an already-clean image), and upscaling a
    simulated low-res (900px) screenshot back up recovers substantially
    cleaner OCR text - it's a no-op on an already-high-res image since it
    only scales up, never down. Autocontrast was tried and DROPPED: it
    measurably degraded OCR accuracy on already-clean synthetic renders
    (331 correct chars -> 190 garbled chars in testing), so it is
    deliberately not applied here."""
    gray = image.convert("L")
    if gray.width < _OCR_MIN_WIDTH:
        scale = _OCR_MIN_WIDTH / gray.width
        gray = gray.resize((round(gray.width * scale), round(gray.height * scale)), Image.LANCZOS)
    return gray


def _ocr_image_full(image: Image.Image) -> dict:
    """Runs OCR once and returns text, mean confidence, AND per-word
    bounding boxes (in the same x0/top/x1/height shape pdfplumber's
    extract_words() uses) - so a screenshot can be positionally parsed
    exactly like a PDF, instead of only ever comparing flattened text."""
    try:
        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractNotFoundError:
        return {"text": "", "confidence": None, "words": []}
    except Exception:
        text = ""
        try:
            text = pytesseract.image_to_string(image)
        except Exception:
            text = ""
        return {"text": text.strip(), "confidence": None, "words": []}

    words: List[dict] = []
    confidences: List[float] = []
    n = len(data.get("text", []))
    for i in range(n):
        word_text = (data["text"][i] or "").strip()
        if not word_text:
            continue
        try:
            conf_val = float(data["conf"][i])
        except (TypeError, ValueError):
            conf_val = -1.0
        if conf_val >= 0:
            confidences.append(conf_val)
        left = float(data["left"][i])
        top = float(data["top"][i])
        width = float(data["width"][i])
        height = float(data["height"][i])
        words.append({"text": word_text, "x0": left, "top": top, "x1": left + width, "height": height})

    text = " ".join(w["text"] for w in words).strip()
    mean_conf = sum(confidences) / len(confidences) if confidences else None
    return {"text": text, "confidence": mean_conf, "words": words}


def extract_image(file_path: str) -> DocumentAnalysis:
    """OCRs a standalone image file (e.g. a screenshot of an Oracle payment
    screen), returning text AND word-position label/value pairs derived
    directly from Tesseract's bounding boxes - never flattened to plain
    text before attempting positional parsing."""
    path = Path(file_path)
    if not path.exists():
        empty = ExtractionResult(text="", has_text=False, used_ocr=True, ocr_low_confidence=False, error="File not found on disk.")
        return DocumentAnalysis(empty, [], {})
    try:
        image = Image.open(str(path)).convert("RGB")
    except Exception as exc:
        empty = ExtractionResult(text="", has_text=False, used_ocr=True, ocr_low_confidence=False, error=f"Could not open image: {exc}")
        return DocumentAnalysis(empty, [], {})

    image = _preprocess_for_ocr(image)
    result = _ocr_image_full(image)
    text = result["text"]
    confidence = result["confidence"]
    words = result["words"]
    low_confidence = confidence is not None and confidence < LOW_CONFIDENCE_THRESHOLD

    extraction = ExtractionResult(
        text=text,
        has_text=len(text.strip()) > 0,
        used_ocr=True,
        ocr_low_confidence=low_confidence,
        pages=[PageResult(page_number=1, text=text, used_ocr=True, ocr_confidence=confidence)],
    )

    positional_pairs: Dict[str, Union[str, float]] = _positional_pairs_from_words([words]) if words else {}
    return DocumentAnalysis(extraction, [], positional_pairs)


def _tables_from_page(p) -> List[TableType]:
    tables: List[TableType] = []
    found = p.extract_tables()
    if not found:
        try:
            found = p.extract_tables(table_settings={
                "vertical_strategy": "text",
                "horizontal_strategy": "text",
                "min_words_vertical": 2,
                "min_words_horizontal": 1,
            })
        except Exception:
            found = []
    for table in found or []:
        cleaned_table = [
            [(cell.strip() if isinstance(cell, str) else cell) for cell in row]
            for row in table
        ]
        tables.append(cleaned_table)
    return tables


def analyze_pdf(file_path: str, need_positional: bool = True) -> DocumentAnalysis:
    """The single entry point for PDF analysis: opens the file with
    pdfplumber exactly once, collecting selectable text, table structure,
    and word coordinates for every page together, then runs OCR (via a
    separate, short-lived PyMuPDF handle) only for pages that need it."""
    path = Path(file_path)
    if not path.exists():
        empty = ExtractionResult(text="", has_text=False, used_ocr=False, ocr_low_confidence=False, error="File not found on disk.")
        return DocumentAnalysis(empty, [], {})

    native_pages: List[str] = []
    tables: List[TableType] = []
    pages_words: List[List[dict]] = []
    try:
        with pdfplumber.open(str(path)) as pdf:
            for p in pdf.pages:
                try:
                    native_pages.append((p.extract_text() or "").strip())
                except Exception:
                    native_pages.append("")
                try:
                    tables.extend(_tables_from_page(p))
                except Exception:
                    pass
                if need_positional:
                    try:
                        pages_words.append(p.extract_words())
                    except Exception:
                        pages_words.append([])
    except Exception as exc:
        empty = ExtractionResult(text="", has_text=False, used_ocr=False, ocr_low_confidence=False, error=f"Could not open PDF: {exc}")
        return DocumentAnalysis(empty, [], {})

    doc = None
    pages: List[PageResult] = []
    any_ocr = False
    any_low_confidence = False
    ocr_page_indexes: set = set()

    for idx, native_text in enumerate(native_pages):
        page_number = idx + 1
        if len(native_text) > MIN_CHARS_PER_PAGE:
            pages.append(PageResult(page_number=page_number, text=native_text, used_ocr=False))
            continue

        any_ocr = True
        ocr_page_indexes.add(idx)
        try:
            if doc is None:
                doc = fitz.open(str(path))
            fitz_page = doc.load_page(idx)
            pix = fitz_page.get_pixmap(matrix=fitz.Matrix(OCR_RENDER_ZOOM, OCR_RENDER_ZOOM))
            image = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            ocr_text, confidence = _ocr_page_image(image)
        except Exception:
            ocr_text, confidence = "", None

        low_conf = confidence is not None and confidence < LOW_CONFIDENCE_THRESHOLD
        if low_conf:
            any_low_confidence = True

        final_text = ocr_text if len(ocr_text) >= len(native_text) else native_text
        pages.append(PageResult(page_number=page_number, text=final_text, used_ocr=True, ocr_confidence=confidence))

    if doc is not None:
        doc.close()

    full_text = "\n".join(p.text for p in pages if p.text).strip()
    extraction = ExtractionResult(
        text=full_text,
        has_text=len(full_text) > 0,
        used_ocr=any_ocr,
        ocr_low_confidence=any_low_confidence,
        pages=pages,
    )

    positional_pairs: Dict[str, Union[str, float]] = {}
    if need_positional and pages_words:
        # OCR'd pages have no real word/coordinate layer worth scanning.
        usable_words = [words for idx, words in enumerate(pages_words) if idx not in ocr_page_indexes]
        if usable_words:
            positional_pairs = _positional_pairs_from_words(usable_words)

    return DocumentAnalysis(extraction, tables, positional_pairs)


def extract_pdf(file_path: str) -> ExtractionResult:
    """Text-only extraction (no tables/positional pairs) - kept for callers
    that only need the text, e.g. testing/debugging scripts."""
    return analyze_pdf(file_path, need_positional=False).extraction


def extract_tables(file_path: str) -> List[TableType]:
    """Table-only extraction - kept for callers that only need tables."""
    return analyze_pdf(file_path, need_positional=False).tables


def extract_positional_pairs(file_path: str) -> Dict[str, Union[str, float]]:
    """Word-position-only extraction - kept for callers/tests that only
    need this. Prefer `analyze_pdf` when text/tables are also needed, to
    avoid opening the file more than once."""
    return analyze_pdf(file_path, need_positional=True).positional_pairs


# ---------------------------------------------------------------------------
# Word-position label:value extraction.
#
# Many real freight/logistics documents lay fields out as label/value BLOCKS
# with no gridlines pdfplumber can turn into a clean table: a "header" line
# of labels (e.g. "MBL No.  Bill of Lading  Job No  IGM No  Index No") with
# its data one line below, column-aligned by x-position rather than by any
# ruling. Some labels instead have their value immediately after them on the
# SAME line ("Total Amount   36,537.00"). Both patterns appear even within a
# single real invoice. This scans word coordinates directly to recover both.
# ---------------------------------------------------------------------------
_LABEL_BLOCKLIST = {"invoice to", "ship to", "sold to", "bill to", "deliver to", "attention to"}
# Qualifier words that turn a bare "Amount" into a PER-LINE-ITEM figure
# ("Charge Amount", "Unit Amount", ...) rather than the document's own
# grand total - see the real-case comment where this is used below.
# Deliberately does NOT include "rate": a real invoice header row commonly
# reads "... Charge Amount Exch. Rate Amount" - the real grand-total
# "Amount" column sits right after "Rate", and blocking on "rate" would
# reject that correct, final "Amount" too (exactly the column this whole
# guard exists to find), not just the "Charge Amount" false positive it
# was written for.
_AMOUNT_QUALIFIER_BLOCKLIST = {"charge", "unit", "line", "item", "freight"}
# A fuzzy-match window is never allowed to START on one of these - a real
# column header/label never begins with a bare preposition/article, so a
# window like "of payment Due date" (from "Terms of payment | Due date",
# two SEPARATE columns) fuzzy-matching a "due date" alias is always the
# window having swept up a neighboring column's trailing word, not a
# genuine label. Blocking the start forces the scan forward to the real
# label's own first word instead.
_WINDOW_START_STOPWORDS = {"of", "the", "a", "an", "and", "or", "to", "in", "on", "at", "is", "as", "for"}
# A captured ID value's first word is sometimes just the tail of the label
# itself ("HAWB number 00066710" - the label is "HAWB number", not a
# standalone "HAWB" alias, so "number" leaks in as if it were part of the
# value). These connector words are never themselves part of a real ID.
_ID_VALUE_SKIP_WORDS = {"number", "no", "no.", "num", "code", "ref", "reference"}
# Real currency codes only - a bare "any 3 letters" check (the previous
# rule) also accepts an adjacent unrelated 3-letter abbreviation in the
# same column ("VAT", "CHG") as if it were the currency.
_KNOWN_CURRENCY_CODES = {"PKR", "USD", "EUR", "GBP", "AED", "CNY", "RMB", "JPY", "SAR", "CAD", "CHF"}
# "Consignee"/"Notify Party" are never extracted as a field, but on an
# AWB/BL their box sits immediately to the right of "Shipper" at the same
# Y-position - without recognizing (and skipping) them as a boundary, the
# vendor_name column's right edge has nothing to stop at and bleeds into
# the consignee's own name on the next line.
_BOUNDARY_PREFIXES = ("consignee", "notify")
_POSITIONAL_NUMERIC_FIELDS = {"invoice_amount", "exchange_rate"}
# Fields whose real value always contains a digit - used to reject a
# same-line "value" that is actually just the start of ANOTHER label.
_DIGIT_REQUIRED_FIELDS = {"invoice_amount", "exchange_rate", "mawb_mbl", "hawb_hbl", "job_number", "invoice_number", "invoice_date", "due_date"}
# These never legitimately contain a space - a captured value that does
# is a column bound that reached one word past the real value.
_ID_ONLY_FIELDS = {"mawb_mbl", "hawb_hbl", "job_number", "invoice_number"}
_LINE_Y_TOLERANCE = 3
_COLUMN_TARGET_FIELDS = {
    "vendor_name", "branch_location", "invoice_number", "invoice_amount", "currency",
    "invoice_date", "due_date", "exchange_rate", "mawb_mbl", "hawb_hbl", "job_number",
}


_REFERENCE_WORD_HEIGHT = 10.0  # typical PDF body-text height in points, the scale these tolerances were tuned against


def _estimate_scale(all_words: List[dict]) -> float:
    """PDF word coordinates are in points (~10pt tall body text); a
    screenshot's OCR coordinates are in PIXELS, which can be any multiple of
    that depending on resolution/zoom. Every distance-based tolerance below
    is scaled by the ACTUAL median word height in this word set, so the same
    logic works whether it is fed 72-DPI PDF points or a 4000px photo."""
    heights = [w.get("height") or (w.get("bottom", w.get("top", 0) + _REFERENCE_WORD_HEIGHT) - w.get("top", 0)) for w in all_words]
    heights = [h for h in heights if h and h > 0]
    if not heights:
        return 1.0
    heights.sort()
    median_height = heights[len(heights) // 2]
    return max(median_height / _REFERENCE_WORD_HEIGHT, 0.1)


def _group_words_into_lines(words: List[dict], y_tolerance: float = _LINE_Y_TOLERANCE) -> List[List[dict]]:
    lines: List[List[dict]] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= y_tolerance:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _is_boundary_phrase(phrase: str) -> bool:
    norm = re.sub(r"'s\b", "", phrase.lower())
    norm = re.sub(r"[^a-z ]", "", norm)
    norm = re.sub(r"\s+", " ", norm).strip()
    return norm.startswith(_BOUNDARY_PREFIXES)


def _segment_line(words: List[dict]) -> List[tuple]:
    """Returns [(canonical_or_None, x0, x1, phrase), ...] left to right.
    "_boundary" is a pseudo-canonical: recognized (so it stops an earlier
    field's same-line/column-width lookup) but never itself extracted."""
    spans = []
    # A real label appears at most once per line - a SECOND occurrence of
    # the same canonical later in the line is virtually always the VALUE
    # itself happening to contain that word (a vendor literally named
    # "DIFFERENT VENDOR NAME LTD" re-matches the "vendor name" alias on
    # its own name), not a genuine second label. Without this guard, that
    # spurious second match wins the same-canonical tie-break in
    # _positional_pairs_from_words purely because it has a shorter,
    # non-overlapping "value" tail, corrupting the real label's value.
    seen_canonicals: set = set()
    i, n = 0, len(words)
    while i < n:
        matched = None
        # Longest window first ("Shipper's Name and Address" as ONE 4-word
        # header) so nothing is left dangling that would otherwise look
        # like same-line value text for a shorter partial match. A window
        # is never allowed to START on a bare preposition/article - see
        # _WINDOW_START_STOPWORDS.
        starts_on_stopword = words[i]["text"].lower().strip(".:,") in _WINDOW_START_STOPWORDS
        for length in (4, 3, 2, 1) if not starts_on_stopword else ():
            if i + length > n:
                continue
            phrase_words = words[i:i + length]
            phrase = " ".join(w["text"] for w in phrase_words)
            if phrase.lower().strip(".:") in _LABEL_BLOCKLIST:
                continue
            if _is_boundary_phrase(phrase):
                matched = ("_boundary", phrase_words[0]["x0"], phrase_words[-1]["x1"], phrase, length)
                break
            canonical = match_header(phrase, threshold=90)
            # A bare "Amount" is a strong invoice_amount alias on its own -
            # but when it's really the tail of an unrecognized compound
            # column header ("Charge Amount", "Unit Amount", ...), matching
            # just the word "Amount" hijacks that PER-LINE-ITEM column as if
            # it were the document's own grand-total "Amount" column
            # (usually a separate column further along the same header row,
            # e.g. real layout "... Charge Amount Exch. Rate Amount" - two
            # distinct "Amount" columns, only the second one is the total).
            # Real case: this silently pulled the first line item's charge
            # instead of the actual invoice total sitting one column over.
            if (
                canonical == "invoice_amount"
                and length == 1
                and i > 0
                and words[i - 1]["text"].strip(".:,/").lower() in _AMOUNT_QUALIFIER_BLOCKLIST
            ):
                continue
            if canonical and canonical in _COLUMN_TARGET_FIELDS and canonical not in seen_canonicals:
                matched = (canonical, phrase_words[0]["x0"], phrase_words[-1]["x1"], phrase, length)
                break
        if matched:
            canonical, x0, x1, phrase, length = matched
            spans.append((canonical, x0, x1, phrase))
            if canonical != "_boundary":
                seen_canonicals.add(canonical)
            i += length
        else:
            w = words[i]
            spans.append((None, w["x0"], w["x1"], w["text"]))
            i += 1
    return spans


def _positional_pairs_from_words(pages_words: List[List[dict]]) -> Dict[str, Union[str, float]]:
    """Label/value pairs from word coordinates - works for both pdfplumber
    words (PDF points, near-exact alignment) and Tesseract OCR words (image
    pixels, where a data column's left edge routinely lands 10-50px away
    from its header's own left edge due to rendering/OCR jitter). Column
    boundaries are therefore the MIDPOINT between adjacent header labels'
    edges rather than a small fixed margin around one label's own position -
    self-calibrating regardless of coordinate scale or that jitter."""
    scale = _estimate_scale([w for words in pages_words for w in words])
    y_tolerance = _LINE_Y_TOLERANCE * scale

    candidates: Dict[str, List[tuple]] = {}
    for words in pages_words:
        lines = _group_words_into_lines(words, y_tolerance)

        for i, line in enumerate(lines):
            spans = _segment_line(line)
            for idx, (canonical, x0, x1, phrase) in enumerate(spans):
                if not canonical or canonical == "_boundary":
                    continue
                specificity = len(phrase.split())

                next_recognized_x0 = float("inf")
                for c2, sx0, _sx1, _txt in spans[idx + 1:]:
                    if c2:
                        next_recognized_x0 = sx0
                        break

                # Column bounds for the STACKED (next-line) lookup: midpoint
                # to the previous/next span's edge, in THIS (header) line.
                prev_x1 = spans[idx - 1][2] if idx > 0 else None
                next_x0 = spans[idx + 1][1] if idx + 1 < len(spans) else None
                left_bound = (prev_x1 + x0) / 2 if prev_x1 is not None else -float("inf")
                right_bound = (x1 + next_x0) / 2 if next_x0 is not None else float("inf")

                needs_digit = canonical in _DIGIT_REQUIRED_FIELDS
                value = None

                same_line_words = [txt for c2, sx0, _sx1, txt in spans[idx + 1:] if sx0 < next_recognized_x0]
                if same_line_words:
                    candidate_text = clean_str(" ".join(same_line_words))
                    if candidate_text and (not needs_digit or any(c.isdigit() for c in candidate_text)):
                        value = candidate_text

                if value is None and i + 1 < len(lines):
                    next_line = lines[i + 1]
                    val_words = [w["text"] for w in next_line if left_bound <= w["x0"] < right_bound]
                    # invoice_amount specifically represents the document's
                    # OWN total, not a per-line-item figure - if a LATER
                    # line ALSO has a value in this same column (a real
                    # multi-row charges table, e.g. an "Amount" column with
                    # one row per line item and the real total several rows
                    # further down), grabbing just the row immediately
                    # below the header would silently return the FIRST
                    # line item's amount instead of the actual total -
                    # worse than not answering at all, since the correct
                    # total (found by the table-cell pass below) is then
                    # skipped, as that pass only fills gaps, never
                    # overwrites. Real case: a debit note's own "Amount"
                    # column had Ocean Freight/Seal Fee/Doc Fee/CRO rows
                    # before its own "TOTAL" row several lines further down.
                    is_repeating_table = canonical == "invoice_amount" and any(
                        any(left_bound <= w["x0"] < right_bound for w in later_line)
                        for later_line in lines[i + 2:]
                    )
                    if val_words and not is_repeating_table:
                        candidate_text = clean_str(" ".join(val_words))
                        if candidate_text and (not needs_digit or any(c.isdigit() for c in candidate_text)):
                            value = candidate_text

                if value:
                    if canonical in _POSITIONAL_NUMERIC_FIELDS:
                        numeric = parse_numeric_amount(value)
                        if numeric is not None:
                            candidates.setdefault(canonical, []).append((specificity, numeric))
                    elif canonical == "currency":
                        # Adjacent-column bleed (e.g. a garbled neighboring
                        # header) can widen this column's bounds - a real
                        # currency value is just the 3-letter code itself,
                        # and must be a code that actually exists (not any
                        # 3 letters - an adjacent column header abbreviation
                        # like "VAT" or "CHG" also happens to be 3 letters).
                        code_match = re.match(r"^([A-Za-z]{3})\b", value)
                        if code_match and code_match.group(1).upper() in _KNOWN_CURRENCY_CODES:
                            candidates.setdefault(canonical, []).append((specificity, code_match.group(1).upper()))
                    elif canonical in _ID_ONLY_FIELDS:
                        # A real MAWB/HAWB/job/invoice number never
                        # contains a space - if the column bound reached
                        # one extra word past the real value ("GFT-8173802
                        # LHE", the destination code trailing after a
                        # table-row HAWB), keep only the first token. A
                        # leading connector word ("HAWB NUMBER 00066710" -
                        # the label itself is "HAWB number", but wasn't
                        # recognized as a 2-word alias, so "number" leaked
                        # into the value) is skipped rather than taken as
                        # the value.
                        tokens = value.split()
                        while len(tokens) > 1 and tokens[0].strip(".:").lower() in _ID_VALUE_SKIP_WORDS:
                            tokens = tokens[1:]
                        candidates.setdefault(canonical, []).append((specificity, tokens[0]))
                    elif canonical == "vendor_name":
                        # A same-line label can appear GLUED (no space) to
                        # the real value right after it - a real case had
                        # "Beneficiary Customer:Xiamen Trans-Carry
                        # Logistics Co.,Ltd" where "Beneficiary" is the
                        # recognized vendor_name alias, but "Customer:" is
                        # a second, embedded sub-label with no space
                        # before the actual company name. A real company
                        # name never starts with a bare word immediately
                        # followed by a colon, so that prefix is stripped.
                        candidates.setdefault(canonical, []).append((specificity, re.sub(r"^[A-Za-z]+:\s*", "", value) or value))
                    else:
                        candidates.setdefault(canonical, []).append((specificity, value))

    results: Dict[str, Any] = {}
    for canonical, cands in candidates.items():
        best_specificity = max(c[0] for c in cands)
        tied = [v for s, v in cands if s == best_specificity]
        # On a tie, prefer the LAST occurrence - grand totals conventionally
        # appear after line items in real invoices.
        results[canonical] = tied[-1]
    return results
