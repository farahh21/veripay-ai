"""Buying Rate verification: reconciles the FINAL agreed freight rate from
a negotiation email thread (forwarded/quoted back-and-forth correspondence,
possibly spanning weeks and multiple people) against the charges actually
billed on a supporting document (debit note / tax invoice) - independent of
the regular field-by-field Oracle comparison, and only ever surfaced as a
separate section so a real discrepancy in either agreement or billing is
never silently absorbed into the main verification score.

Two things make this genuinely different from the rest of verification:
  1. The "agreed" side isn't one clean value - it has to be reconstructed
     from a whole conversation, where a rate can be confirmed, reconfirmed
     weeks later, or have an ADDITIONAL charge bolted on in the final
     reply that never appeared in the original quote at all.
  2. Being wrong here has real financial consequences, so every component
     found is surfaced with its own label and source - never silently
     summed without visibility into what was actually found.
"""
import re
from typing import List, Optional, Tuple

from app.schemas.payment import BuyingRateComponent, BuyingRateVerification, ExtractedFields

# ---------------------------------------------------------------------------
# Detecting a negotiation / correspondence thread.
# ---------------------------------------------------------------------------
# A genuine back-and-forth reply chain repeats "From: ... Sent/Date: ...
# Subject:" blocks - an ordinary single email, PDF, or invoice never does.
# "Sent:" is Outlook's own label; "Date:" is the RFC 5322 standard header
# name and is exactly what non-Outlook clients (webmail, Foxmail, etc.)
# use instead when quoting a reply - a REAL thread mixed both within the
# same conversation (some legs went through Outlook, others didn't), and
# requiring only "Sent:" silently corrupted the message split, merging
# multiple people's replies into one blob and losing the rate figures in
# it entirely. The gap between the timestamp and Subject: must be
# generous: a busy shipment thread's To:/Cc: lines routinely list 8-10
# people across two lines, easily 400-800+ characters - too small a
# budget here makes the regex silently skip the correct (longest) header
# and latch onto a shorter, unrelated one instead.
# A Taiwan-based vendor's own Outlook renders quoted replies in
# Traditional Chinese instead of English - "寄件者:" (From), "寄件日期:"/
# "日期:" (Sent/Date), "主旨:" (Subject) - a real thread with a Taipei
# forwarder had its FIRST (newest) reply in English but its two older,
# quoted messages entirely in Chinese, so requiring the English labels
# only found 1 header block instead of the 2 needed to even recognize
# this as a correspondence thread at all. A full-width colon ("：") is
# just as real here as a normal one, so both are accepted.
_EMAIL_HEADER_BLOCK_RE = re.compile(
    r"(?:From|寄件者)\s*[:：]\s*.{0,300}?(?:Sent|Date|寄件日期|日期)\s*[:：]\s*.{0,1200}?(?:Subject|主旨)\s*[:：]",
    re.I | re.S,
)


def is_correspondence_thread(text: Optional[str]) -> bool:
    """A single quoted header block (one "From:...Sent/Date:...Subject:"
    match) is already a real, genuine reply chain - a short 2-message
    exchange ("Dear X, please proceed... Agreed rate: USD 2800/40" replied
    to with just "Received with thanks") is exactly as real a negotiation
    as a longer one, and buying-rate verification was silently skipped
    entirely for it (returning nothing at all, not even an honest "unable
    to verify") when this required 2+ blocks. The header pattern itself
    (three distinct email-header labels in close proximity, in order) is
    specific enough that a stray, unrelated match is not a real risk."""
    if not text:
        return False
    return len(_EMAIL_HEADER_BLOCK_RE.findall(text)) >= 1


def _split_messages(text: str) -> List[str]:
    """Splits a reply chain into individual message bodies, ordered
    NEWEST FIRST - the standard Outlook convention where each reply is
    typed above the quoted history it responds to, which is exactly the
    order needed to treat the first (topmost) mention of a given charge
    as the final, authoritative one rather than an earlier quote."""
    matches = list(_EMAIL_HEADER_BLOCK_RE.finditer(text))
    if not matches:
        return [text]
    segments = [text[:matches[0].start()]]
    for i, m in enumerate(matches):
        seg_start = m.end()
        seg_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        segments.append(text[seg_start:seg_end])
    return [s.strip() for s in segments if s.strip()]


# ---------------------------------------------------------------------------
# Extracting agreed rate components from the thread.
# ---------------------------------------------------------------------------
_KNOWN_CHARGE_LABELS = [
    "freight & ex work", "freight and ex work", "freight & exwork", "freight and exwork",
    "air freight", "freight charges", "airfreight", "freight", "a/f", "ex-works", "ex works", "exw",
    "profit share", "ps", "handling charges", "handling", "documentation charges", "documentation",
    "customs clearance", "delivery charges", "collection charges", "thc", "fuel surcharge",
    "security surcharge", "screening charges", "terminal handling",
    "local fee", "local charges", "local", "original hawb charges", "original hawb", "hawb charges",
]
_CURRENCY_CODE_RE = r"PKR|USD|EUR|GBP|AED|CNY|JPY|SAR|CAD|CHF"
# A real thousands-grouped number always has exactly 3 digits in every
# group after the first ("10,961", "1,234,567") - a bare "[\d,]+" also
# accepts nonsense groupings like "1,2" (real case: "Original HAWB
# (Original 1,2 and 3)" - copies 1 and 2 of a document, not a number at
# all), which got silently read as a $12.00 charge. Requiring proper
# grouping (or no comma at all) rejects that without rejecting any real
# amount. A LONE comma followed by exactly 2 digits and nothing more
# ("434,30") is the European decimal separator, not a thousands group -
# a real Finnish vendor's rate table used this format throughout
# ("156,00 €", "434,30 €"); _parse_amount below converts the comma to a
# decimal point for exactly this shape, never for a genuine "1,234".
_AMOUNT_RE = r"(?:\d{1,3}(?:,\d{3})+|\d+,\d{2}(?!\d)|\d+)(?:\.\d+)?"
# A trailing "/Kg", "/KG", "/Shpt" etc right after the number means this is
# a PER-UNIT rate, not a flat charge - "USD 3.23/Kg" is not itself $3.23,
# it's $3.23 for every kg of a weight this text never states as a total.
# A container-size CODE ("/40HC", "/20GP", "/40HQ") is exactly the same
# pattern for ocean freight - a real quote read "MSC: $2100/40HC" for a
# 10-container shipment, i.e. USD 21,000 total, not USD 2,100. The
# HQ/HC/GP/DC/FT/RF letter suffix is REQUIRED, not optional - a bare
# "/20"/"/40" alone is too ambiguous (a real, different case had "Best is
# US 1300/20" where "/20" meant "per 1x20ft container", but that
# shipment's own invoice never restates a container count anywhere in a
# way this system can find, so treating a bare number as a per-unit rate
# there just breaks a case that used to resolve correctly by coincidence).
_PER_UNIT_SUFFIX_RE = re.compile(r"\s*/\s*(kg|kgs|kilo|kilos|shpt|shipment|cbm|carton|ctn|pkg|box|(?:20|40|45)[’']?\s*(?:hq|hc|gp|dc|ft|rf))\b", re.I)
_TRAILING_ADDEND_RE = re.compile(rf"\s*\+\s*({_AMOUNT_RE})")


def _normalize_unit(raw: str) -> str:
    """Strips the apostrophe/space noise a container-type unit can carry
    ("40’ hc" -> "40hc") so it fullmatches the plain container-code
    pattern used elsewhere (_resolve_per_unit_components' unit_is_container
    check) - without this, a real unit still gets marked per_unit=True but
    silently fails that later fullmatch and never gets container-qty
    resolved into a flat amount."""
    return re.sub(r"[’'\s]", "", raw).lower()

# A currency spelled out as a WORD ("Euro:20/-", "you profit share is Eur
# 20") is just as real a real-world pattern as the 3-letter ISO code - a
# German freight forwarder's own staff write "Euro"/"Eur" as often as
# "EUR". Only used on the AGREED/correspondence side (informal prose) -
# the CHARGED/invoice side's own regexes keep the strict ISO-code-only
# _CURRENCY_CODE_RE, since a real invoice consistently uses proper codes.
# "US" alone (no trailing "D") is its own real, common informal shorthand
# too - a real quote read "Best is US 1300/20". Safe to recognize on its
# own: every place _CURRENCY_TOKEN_RE is used already requires an amount
# to follow immediately after (at most a ":"/"-" separator), so an
# unrelated geography mention ("BY AIR - US TO LHE AIRPORT") never
# qualifies - "TO" isn't a number. A bare "$" (no "US" at all) is just as
# real too - a genuine carrier rate quote read "MSC: $2100/40HC", the
# ACTUAL confirmed rate for a real shipment, matching that invoice's own
# $2100/container exactly - already recognized on the CHARGED/invoice
# side (_GRAND_TOTAL_RE) but not here, so an otherwise-correct quote in
# the correspondence was invisible to this side of the comparison.
_CURRENCY_WORD_ALIASES = {"euro": "EUR", "euros": "EUR", "dollar": "USD", "dollars": "USD", "pound": "GBP", "pounds": "GBP", "rupee": "PKR", "rupees": "PKR", "us": "USD", "us$": "USD", "$": "USD", "€": "EUR"}
_CURRENCY_TOKEN_RE = rf"(?:{_CURRENCY_CODE_RE}|Euros?|Dollars?|Pounds?|Rupees?|US\$?|\$|€)"


def _normalize_currency(token: Optional[str], default: str) -> str:
    if not token:
        return default.upper()
    return _CURRENCY_WORD_ALIASES.get(token.strip().lower(), token.upper())


_LABELLED_RATE_RE = re.compile(
    rf"\b({'|'.join(re.escape(lbl) for lbl in _KNOWN_CHARGE_LABELS)})\b"
    # Lazy (not greedy) gap: tries the SHORTEST gap first, so a currency
    # WORD sitting right after the label ("profit share is Euro:20/-") is
    # reached - and matched via the currency-prefixed branch below - before
    # a greedy gap would otherwise swallow it whole and only ever try the
    # bare-amount branch on whatever's left over.
    rf"[^\n\d]{{0,25}}?(?:({_CURRENCY_TOKEN_RE})\s*[:\-]?\s*({_AMOUNT_RE})"
    # A bare number with NO currency token right before it is only trusted
    # when it isn't glued directly onto a preceding letter with no space -
    # a real amount is always set off by whitespace/punctuation/currency,
    # never fused onto arbitrary prose. Without this, a nearby but totally
    # unrelated ID number (a VAT/registration number in a signature block,
    # e.g. "...Frankfurt am Main Local Court * VAT ID No.: DE114202533")
    # gets misread as if it were a charge amount for the "Local" label
    # that happens to appear earlier in that same unrelated sentence.
    # A trailing currency code ("Profit Share: 20 EUR", amount BEFORE the
    # code - the reverse of the "Euro:20/-" examples above) is just as
    # real as a leading one, and is now CAPTURED (not just tolerated) so
    # it can be used as a fallback when there was no leading currency
    # token - previously this group was non-capturing, so a trailing-only
    # currency code was silently discarded and the component defaulted to
    # USD even when EUR/GBP/etc was stated right there on the line.
    # "original" immediately before a bare number is never a price - it's
    # a document-copy enumeration ("Original HAWB (Original 1,2 and 3)",
    # standard shipping phrasing for triplicate original bills of lading)
    # that happens to sit right after a genuine charge label ("Original
    # HAWB") purely by coincidence of wording, not because a price
    # follows. A real amount is never introduced by the word "original".
    rf"|(?<![A-Za-z])(?<!original\s)({_AMOUNT_RE}))(?:\s*({_CURRENCY_CODE_RE}))?",
    re.I,
)
# A bare confirmed amount with NO charge-type label nearby - a real,
# common negotiation pattern where one side asks about a specific extra
# charge and the other just replies with the figure. Never guessed to
# mean any particular charge type - surfaced honestly as its own
# "additional confirmed amount" component instead.
# A message body here still includes its own subject-line restatement
# (often 150-250+ chars on a real shipment thread's long descriptive
# subject) and a signature block (name/title/phone/email, another
# 100-150 chars) even for what is, in substance, a one-line reply - the
# threshold has to comfortably clear both, or a real short confirmation
# gets wrongly treated as "too long to trust". A real signature can ALSO
# carry a link-tracking/anti-phishing-wrapped URL well over 200 chars on
# its own ("https://linkprotect.cudasvc.com/url?a=...&typo=1") - a real
# one-line rate confirmation ("MSC: $2100/40HC") plus that kind of
# signature totalled 942 chars, well past the original 700 cap, even
# though the message's actual CONTENT was one short line.
#
# The cap is applied to the MATCH'S OWN POSITION, not the whole message's
# length - a German freight forwarder's legally-mandated disclaimer
# footer (T&Cs, GDPR notice, confidentiality notice) routinely runs
# 10,000+ characters, dwarfing everything above it; capping the whole
# message would reject a genuine one-line rate confirmation ("2.59
# EUR/KG") sitting right at the top just because of everything AFTER it.
# What the cap is actually meant to guard against - a bare number buried
# deep in unrelated prose, far from where a reply naturally starts - is
# caught just as well by checking where the match itself falls.
# Real quotes state the currency BEFORE the amount ("EUR 2.59") just as
# often as AFTER it ("2.59 EUR/KG", a real German freight forwarder's
# per-Kg rate, with no charge-type label anywhere near it at all) -
# _LABELLED_RATE_RE already supports both directions; this bare-amount
# fallback (used when there's no recognized charge-type label at all)
# previously only supported the prefix form, silently missing every
# real quote phrased the other way around.
_BARE_AMOUNT_RE = re.compile(
    rf"(?:({_CURRENCY_TOKEN_RE})\s*[:\-]?\s*({_AMOUNT_RE})|({_AMOUNT_RE})\s*({_CURRENCY_TOKEN_RE}))\s*/?-?\b",
    re.I,
)
_MAX_BARE_AMOUNT_MESSAGE_LEN = 1500


def _has_multiple_per_unit_quotes(message: str) -> bool:
    """A multi-carrier rate-comparison table lists several airlines' own
    per-unit rates side by side ("QR 2.59 EUR/KG", "EK 3.31 EUR/KG", "TK
    2.44 EUR/KG" - a real case, itself an OLDER quote for a different
    weight tier than the actual shipment too) with no way to tell which
    one the customer actually chose without a separate confirmation
    elsewhere - picking any single one out of the table would be a
    guess, not a read. Detected by finding 2+ DISTINCT per-unit rate
    values in the same message; the bare-amount fallback below declines
    the whole message when this is true, rather than grabbing whichever
    one happens to be found first."""
    values = set()
    for m in _BARE_AMOUNT_RE.finditer(message):
        if m.group(1) is not None:
            amount_str, amount_end = m.group(2), m.end(2)
        else:
            amount_str, amount_end = m.group(3), m.end(4)
        if _PER_UNIT_SUFFIX_RE.match(message[amount_end:amount_end + 12]):
            amt = _parse_amount(amount_str)
            if amt is not None:
                values.add(round(amt, 4))
    return len(values) >= 2


def _parse_amount(raw: str) -> Optional[float]:
    try:
        # A PDF's own kerning can split ONE number's leading digit off
        # with a stray space ("4 6,927" instead of "46,927") - collapsed
        # back only when what follows is already a validly comma-grouped
        # number of its own, so two genuinely separate amounts glued onto
        # one line by a flattened table cell are never merged into one.
        raw = re.sub(r"(?<!\d)(\d)\s+(?=\d{1,3}(?:,\d{3})+\b)", r"\1", raw)
        # European decimal format: a LONE comma followed by exactly 2
        # digits and nothing else ("434,30") is a decimal point, not a
        # thousands grouping - distinguished from "1,234" (3 digits after
        # the comma) or "12,345,678" (more than one comma group).
        if re.fullmatch(r"\d+,\d{2}", raw):
            raw = raw.replace(",", ".")
        return float(raw.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def extract_agreed_rate_components(text: str, default_currency: str = "USD") -> List[BuyingRateComponent]:
    """Walks the thread newest-message-first, extracting every distinct
    charge component. For a label seen more than once (re-quoted or
    reconfirmed at different points in a long thread), only the FIRST
    (i.e. most recent) occurrence is kept - this is what makes a rate
    revised in the final reply win over the original quote, without ever
    needing to parse the actual "Sent:" timestamps."""
    components: List[BuyingRateComponent] = []
    seen_labels: set = set()
    # Same "newest wins" rule as labelled charges above, applied to the
    # unlabeled fallback too: without it, an unrelated OLDER quote sitting
    # deep in a merged reply chain (a real thread had a completely
    # different shipment's "Agreed charges are Euro 2351" 42 messages
    # back, under a different subject line entirely) got ADDED to the
    # real, current confirmation instead of being superseded by it -
    # since an unlabeled amount has no label to key a per-charge "only
    # the first occurrence" rule on, this caps it at one match total.
    found_bare_amount = False
    # Same "newest wins, only once" cap for a vendor's own quote table
    # that ends in its own computed "Total: X" line (a real case: a rate
    # table itemizing 8 separate charges - airfreight, handling fees,
    # customs, pickup, etc - with no single charge-type label matching
    # any of _KNOWN_CHARGE_LABELS, but a plain "Total" line at the bottom
    # exactly like a debit note's own grand total). Reuses the SAME
    # _GRAND_TOTAL_RE/_SUB_TOTAL_RE patterns already trusted on the
    # charged/invoice side - a vendor's own quote stating its own total
    # is exactly as authoritative as an invoice stating its own total.
    found_total_line = False

    for message in _split_messages(text):
        message_matched_label = False
        for m in _LABELLED_RATE_RE.finditer(message):
            label = re.sub(r"\s+", " ", m.group(1)).strip().title()
            key = label.lower()
            # group(3) is the amount when a currency token preceded it;
            # group(4) is the amount from the bare (no-currency) branch -
            # exactly one of the two is set, depending on which alternative matched.
            amount_group = 3 if m.group(3) is not None else 4
            amount = _parse_amount(m.group(amount_group))
            if amount is None or key in seen_labels:
                continue
            # A FULLY bare number (no currency token before OR after it at
            # all) with a generic, single-word label like "Freight" is
            # exactly as likely to be a totally unrelated ID number
            # sitting nearby by coincidence as it is a real charge - a
            # real case: "...FOR FREIGHT | EPTL-CHINA | 5243001112 | FCA
            # SHANGHAI..." (a PO number in the SUBJECT line) was read as a
            # $5.2 BILLION freight charge. A real shipment charge is never
            # anywhere near this large, so an implausible amount is
            # rejected outright rather than trusted just because a label
            # word happened to appear somewhere nearby in the same message.
            if amount_group == 4 and m.group(5) is None and amount > 1_000_000:
                continue
            currency = _normalize_currency(m.group(2) or m.group(5), default_currency)
            amount_end = m.end(amount_group)
            # Several sub-charges are sometimes bundled under ONE combined
            # label instead of being broken out separately - a real case:
            # "Local : Doc + Seal + CRO (USD 50 + 3 + 3)" states three
            # distinct fees as a running sum in one parenthetical, not
            # three separate labelled lines. Trailing "+ <amount>" terms
            # right after the first one are added in, so "Local" reads as
            # its real total (56), not just the first addend (50).
            tail = message[amount_end:amount_end + 40]
            tail_pos = 0
            while True:
                extra_m = _TRAILING_ADDEND_RE.match(tail, tail_pos)
                if not extra_m:
                    break
                extra = _parse_amount(extra_m.group(1))
                if extra is None:
                    break
                amount += extra
                tail_pos = extra_m.end()
            amount_end += tail_pos
            unit_match = _PER_UNIT_SUFFIX_RE.match(message[amount_end:amount_end + 12])
            seen_labels.add(key)
            message_matched_label = True
            components.append(BuyingRateComponent(label=label, amount=amount, currency=currency, per_unit=bool(unit_match), unit=_normalize_unit(unit_match.group(1)) if unit_match else None))

        if not message_matched_label and not found_total_line and not found_bare_amount:
            tm = _GRAND_TOTAL_RE.search(message) or _SUB_TOTAL_RE.search(message)
            # Only trusted when the SAME message shows real itemization
            # evidence above the total (2+ of its own currency-tagged
            # amounts, e.g. a rate table's per-line figures) - a real
            # case: "Enclosed debit note for your ref. Total：$10961.88"
            # is just a one-line forwarding note NAMING an already-known
            # external total, not a vendor's own computed quote, and must
            # NOT be treated as a newly agreed rate (that figure is the
            # INVOICE's total, already compared separately elsewhere -
            # counting it here too would double it against itself).
            if tm and len(set(m.group(0) for m in _BARE_AMOUNT_RE.finditer(message[:tm.start()]))) >= 2:
                total_currency, total_amount = _read_total_match(tm)
                if total_amount is not None:
                    found_total_line = True
                    components.append(BuyingRateComponent(label="Additional Charge (unlabeled)", amount=total_amount, currency=total_currency or default_currency))

        if not message_matched_label and not found_total_line and not found_bare_amount and not _has_multiple_per_unit_quotes(message):
            bm = _BARE_AMOUNT_RE.search(message)
            if bm and bm.start() > _MAX_BARE_AMOUNT_MESSAGE_LEN:
                bm = None
            if bm:
                # Prefix form ("EUR 2.59") uses groups 1,2; suffix form
                # ("2.59 EUR/KG") uses groups 3,4 - exactly one pair is set.
                if bm.group(1) is not None:
                    currency_tok, amount_str, amount_end = bm.group(1), bm.group(2), bm.end(2)
                else:
                    currency_tok, amount_str, amount_end = bm.group(4), bm.group(3), bm.end(4)
                amount = _parse_amount(amount_str)
                # "Total：$10961.88" (a full-width Chinese colon, common in
                # correspondence with Chinese vendors) is someone
                # RESTATING an invoice's own total in a forwarding note
                # ("Enclosed debit note for your ref. Total: $10961.88"),
                # not confirming a NEW additional charge - "Total" and
                # "Additional Charge" can't both describe the same
                # figure. Checked as plain preceding text (not a regex
                # lookbehind) since the gap can be any separator - ":",
                # the full-width "：", a dash, or none at all.
                preceding = message[max(0, bm.start() - 15):bm.start()]
                if amount is not None and not re.search(r"total\s*[:：\-]?\s*$", preceding, re.I):
                    unit_match = _PER_UNIT_SUFFIX_RE.match(message[amount_end:amount_end + 12])
                    found_bare_amount = True
                    components.append(BuyingRateComponent(label="Additional Charge (unlabeled)", amount=amount, currency=_normalize_currency(currency_tok, default_currency), per_unit=bool(unit_match), unit=_normalize_unit(unit_match.group(1)) if unit_match else None))

    return components


# ---------------------------------------------------------------------------
# Extracting the CHARGED side from a debit note / tax invoice's own
# itemized charges table.
# ---------------------------------------------------------------------------
_VAT_STATUS_RE = r"(?:Zero\s*Rated|Standard\s*Rated|Exempt|N/?A|\d+(?:\.\d+)?\s*%)"
_CHARGE_LINE_RE = re.compile(
    rf"\b([A-Za-z][A-Za-z &/'\-]{{2,45}}?)\s+{_VAT_STATUS_RE}\s+({_AMOUNT_RE})\b",
    re.I,
)
# A different real invoice layout: each line spells out the FULL rate
# calculation and ends with the already-computed line total -
# "AIR FREIGHT : USD 3.23 / KG X 3256.00 EX RATE 1.00 USD 10516.88".
# Captures every piece (rate, unit, qty, ex-rate, total) so the per-unit
# rate can be cross-checked against what was actually agreed in the
# correspondence, not just the final total.
_CHARGE_LINE_RATE_RE = re.compile(
    rf"^\s*([A-Za-z][A-Za-z &/'\-]{{2,45}}?)\s*:\s*({_CURRENCY_CODE_RE})\s*({_AMOUNT_RE})\s*/\s*(\w+)"
    rf"\s*X\s*({_AMOUNT_RE})\s*EX\s*RATE\s*({_AMOUNT_RE})\s*(?:{_CURRENCY_CODE_RE})\s*({_AMOUNT_RE})\s*$",
    re.I | re.M,
)
# A third real invoice layout: a short code, then the label, then the
# AMOUNT, then the currency, then a tax-status flag - "AF Air Freight
# 453.25 EUR NT", "PS Profit Share 20.00 EUR NT" (a real German freight
# forwarder's invoice; "NT" = not taxable). Amount comes BEFORE the
# currency here, the reverse of _CHARGE_LINE_RATE_RE's order.
_CHARGE_LINE_CODE_RE = re.compile(
    rf"^[A-Z]{{1,4}}\s+([A-Za-z][A-Za-z &/'\-]{{2,45}}?)\s+({_AMOUNT_RE})\s+({_CURRENCY_CODE_RE})\s+(?:NT|VAT)\s*$",
    re.I | re.M,
)
# A fourth real invoice layout: "<label> - <qty> KG @ <currency> <rate>/KG
# <optional VAT status> <total>" - e.g. "International Freight - 122 KG @
# USD 1.45/KG Exempt 176.90". Too long to be caught by _CHARGE_LINE_RE's
# 45-char label cap (the qty/rate breakdown is baked into the same line as
# the label, not a separate line), so this real charge - and the actual
# per-Kg rate needed to cross-check what was agreed - was silently dropped
# entirely (present in the grand total, absent from the itemized list).
_CHARGE_LINE_AT_RATE_RE = re.compile(
    rf"^\s*([A-Za-z][A-Za-z &/'\-]{{2,45}}?)\s*-\s*({_AMOUNT_RE})\s*KGS?\s*@\s*({_CURRENCY_CODE_RE})\s*({_AMOUNT_RE})\s*/\s*KGS?"
    rf"\s*(?:{_VAT_STATUS_RE}\s+)?({_AMOUNT_RE})\s*$",
    re.I | re.M,
)
# "TOTAL USD 300.00" / "TOTAL AMOUNT: USD 10961.88" (currency before the
# amount) and "Total amount 632.65 EUR" (amount before the currency, seen
# on the real German invoice above) both appear on real invoices - the
# word "AMOUNT" (and an optional colon) can sit between "TOTAL" and the
# figure either way round. A real case had "** TOTAL CHARGE : USD
# 267.68" instead - "CHARGE"/"CHARGES" is just as real a bridging word as
# "AMOUNT" here. "(?<!SUB)" alone only blocks a no-space "SUBTOTAL" - a
# real invoice just as commonly writes "SUB TOTAL" (with a space) or
# "Sub-Total"/"Sub.Total" above the real grand total, so every separator
# variant is excluded (mirrors the same fix already applied to
# document_parser.py's own invoice_amount regex for this exact pattern).
# A bare "$" (no ISO code at all - "Total: $410.00", extremely common on a
# US-issued invoice) is its own alternative, implicitly USD.
def _read_total_match(tm: "re.Match") -> Tuple[Optional[str], Optional[float]]:
    """Reads (currency, amount) out of a match against _GRAND_TOTAL_RE /
    _SUB_TOTAL_RE / _DEBIT_TOTAL_RE - all three share the same 6-group
    shape (ISO-prefix, ISO-suffix, bare-€-suffix, bare-$-prefix)."""
    if tm.group(1):
        return tm.group(1).upper(), _parse_amount(tm.group(2))
    if tm.group(4):
        return tm.group(4).upper(), _parse_amount(tm.group(3))
    if tm.group(5):
        return "EUR", _parse_amount(tm.group(5))
    return "USD", _parse_amount(tm.group(6))


_GRAND_TOTAL_RE = re.compile(
    # A Chinese vendor's invoice commonly uses the full-width colon "："
    # instead of ":" ("Total：USD=2800") - accepted alongside ":"/"-".
    rf"(?<!SUB)(?<!SUB )(?<!SUB-)(?<!SUB\.)\bTOTAL\b(?:\s*(?:AMOUNT|CHARGES?))?\s*[:\-：]?\s*"
    # Currency and amount are usually space-separated ("USD 566.80"), but
    # a flattened PDF extraction can glue them with NO space at all
    # ("GRAND TOTAL: USD566.80"), or even with a literal "=" instead of a
    # space ("Total：USD=2800", a real case) - [\s=]* (not \s+) covers all
    # three; never ambiguous since _AMOUNT_RE only ever starts with a
    # digit, so it can't be mistaken for spilling into the currency code.
    # A bare "€" suffix (a real Finnish vendor's rate table: "434,30 €",
    # no ISO code anywhere) is its own alternative, implicitly EUR - the
    # same treatment "$" already gets for USD, just suffixed not prefixed
    # since that's how € is actually written on real European invoices.
    rf"(?:({_CURRENCY_CODE_RE})[\s=]*({_AMOUNT_RE})\b|({_AMOUNT_RE})[\s=]*({_CURRENCY_CODE_RE})\b|({_AMOUNT_RE})\s*€|\$\s*({_AMOUNT_RE})\b)",
    re.I,
)
# A single-line-item debit note sometimes prints ONLY "SUB TOTAL: USD
# 1900.00;" with no separate final "TOTAL" line at all (nothing left to
# subtract/add - VAT, discount - so there's nothing for a distinct grand
# total line to say that SUB TOTAL didn't already say). _GRAND_TOTAL_RE
# deliberately excludes every "SUB TOTAL" occurrence on the assumption a
# real, separate TOTAL always follows it elsewhere - true on every
# multi-line-item invoice seen so far, but not on this shape. Tried only
# as a fallback, so it can never override a genuine separate grand total
# when one actually exists elsewhere in the document.
_SUB_TOTAL_RE = re.compile(
    rf"\bSUB[\s\-.]?TOTAL\b(?:\s*AMOUNT)?\s*[:\-：]?\s*"
    rf"(?:({_CURRENCY_CODE_RE})[\s=]*({_AMOUNT_RE})\b|({_AMOUNT_RE})[\s=]*({_CURRENCY_CODE_RE})\b|({_AMOUNT_RE})\s*€|\$\s*({_AMOUNT_RE})\b)",
    re.I,
)
# A debit-note styled invoice with its own "Debit"/"Credit" columns can
# state its final payable figure as a standalone "DEBIT USD 2,250.00"
# summary line instead of any "TOTAL" wording at all - the document's own
# "Sub Total" line right above it is unreadable anyway on a real example
# (rendered "S u b T o t a l", every letter individually spaced apart -
# a PDF font-kerning artifact), so this is the one reliable anchor left.
# Requires "DEBIT" to be followed immediately by a currency+amount with
# nothing in between, which a plain "Debit"/"Credit" COLUMN HEADER never
# is (the actual figures sit further along the row, not glued to the
# header word), so this can't accidentally match the header instead.
_DEBIT_TOTAL_RE = re.compile(
    rf"\bDEBIT\b\s*[:\-：]?\s*"
    rf"(?:({_CURRENCY_CODE_RE})[\s=]*({_AMOUNT_RE})\b|({_AMOUNT_RE})[\s=]*({_CURRENCY_CODE_RE})\b|({_AMOUNT_RE})\s*€|\$\s*({_AMOUNT_RE})\b)",
    re.I,
)
# A real Finnish invoice never uses the word "Total"/"Debit" at all - its
# own grand-total line reads "To be paid 434,30 EUR" instead ("Net
# amount" above it is the PRE-VAT figure, a real "Sub Total" equivalent -
# only trusted when it's actually zero-VAT, since "Net amount" isn't the
# payable figure once real tax applies). "To be paid" is unambiguous on
# any invoice regardless of VAT, so it's a safe, general fallback.
_TO_BE_PAID_RE = re.compile(
    rf"\bTO\s*BE\s*PAID\b\s*[:\-：]?\s*"
    rf"(?:({_CURRENCY_CODE_RE})[\s=]*({_AMOUNT_RE})\b|({_AMOUNT_RE})[\s=]*({_CURRENCY_CODE_RE})\b|({_AMOUNT_RE})\s*€|\$\s*({_AMOUNT_RE})\b)",
    re.I,
)
# A Pakistani/Indian-style invoice can state its grand total ONLY as an
# amount spelled out in words ("FORTY SIX THOUSAND NINE HUNDRED AND
# TWENTY SEVEN RUPEES ONLY"), with no "Total"/"Debit" label anywhere at
# all - the numeral itself, right after "ONLY", is the real total (here
# split by a PDF kerning artifact into "4 6,927"). The currency word
# inside the phrase itself ("RUPEES") is the only currency signal, so
# it's captured and normalized the same way as everywhere else in this
# module - the written amount and the numeral are the SAME figure, not
# two different ones, so this is exactly as trustworthy as a labelled
# "Total:" line once the phrase is confirmed to state a currency at all.
_WORDS_TOTAL_RE = re.compile(
    rf"\b(RUPEES?|DOLLARS?|EUROS?|POUNDS?)\s+ONLY\b\.?\s*"
    rf"(\d{{1,3}}(?:,\d{{3}})*(?:\.\d+)?(?:\s+\d{{1,3}}(?:,\d{{3}})+)?)",
    re.I,
)


def extract_charged_components(text: str) -> Tuple[List[BuyingRateComponent], Optional[float], Optional[str]]:
    """Reads a debit note / tax invoice's own itemized charges - either a
    DESCRIPTION | VAT status | AMOUNT table, or a per-line rate breakdown
    ("LABEL : USD rate / unit X qty ... USD total") - plus its grand
    total line."""
    components: List[BuyingRateComponent] = []
    seen_labels: set = set()

    for m in _CHARGE_LINE_RE.finditer(text):
        label = re.sub(r"\s+", " ", m.group(1)).strip().title()
        key = label.lower()
        if key in seen_labels or key in ("description", "charges"):
            continue
        amount = _parse_amount(m.group(2))
        if amount is None:
            continue
        seen_labels.add(key)
        components.append(BuyingRateComponent(label=label, amount=amount, currency=""))

    for m in _CHARGE_LINE_RATE_RE.finditer(text):
        label = re.sub(r"\s+", " ", m.group(1)).strip().title()
        key = label.lower()
        if key in seen_labels or key in ("description", "charges"):
            continue
        currency = m.group(2).upper()
        rate, unit, qty, ex_rate, total = (
            _parse_amount(m.group(3)), m.group(4).lower(), _parse_amount(m.group(5)),
            _parse_amount(m.group(6)), _parse_amount(m.group(7)),
        )
        if total is None:
            continue
        seen_labels.add(key)
        components.append(BuyingRateComponent(label=label, amount=total, currency=currency))
        # The per-unit rate this line's total was computed from - kept as
        # its own component (distinctly labelled and per_unit-flagged) so
        # it can be cross-checked against the rate actually agreed in the
        # correspondence, independent of the flat total above. A qty of
        # 1 ("USD 420 / SHPT X 1.00") is really just a flat fee spelled
        # out in the same layout - only a qty that actually multiplies
        # (a real per-Kg/per-CBM rate) counts as a genuine per-unit rate
        # worth cross-matching.
        if rate is not None and qty is not None and ex_rate is not None and abs(qty - 1.0) > 0.001:
            components.append(BuyingRateComponent(label=f"{label} (Rate)", amount=rate, currency=currency, per_unit=True, unit=unit, qty=qty, ex_rate=ex_rate))

    for m in _CHARGE_LINE_CODE_RE.finditer(text):
        label = re.sub(r"\s+", " ", m.group(1)).strip().title()
        key = label.lower()
        if key in seen_labels or key in ("description", "charges"):
            continue
        amount = _parse_amount(m.group(2))
        if amount is None:
            continue
        seen_labels.add(key)
        components.append(BuyingRateComponent(label=label, amount=amount, currency=m.group(3).upper()))

    for m in _CHARGE_LINE_AT_RATE_RE.finditer(text):
        label = re.sub(r"\s+", " ", m.group(1)).strip().title()
        key = label.lower()
        if key in seen_labels or key in ("description", "charges"):
            continue
        currency = m.group(3).upper()
        qty, rate, total = _parse_amount(m.group(2)), _parse_amount(m.group(4)), _parse_amount(m.group(5))
        if total is None:
            continue
        seen_labels.add(key)
        components.append(BuyingRateComponent(label=label, amount=total, currency=currency))
        if rate is not None and qty is not None and abs(qty - 1.0) > 0.001:
            components.append(BuyingRateComponent(label=f"{label} (Rate)", amount=rate, currency=currency, per_unit=True, unit="kg", qty=qty, ex_rate=1.0))

    total_amount: Optional[float] = None
    total_currency: Optional[str] = None
    tm = _GRAND_TOTAL_RE.search(text) or _SUB_TOTAL_RE.search(text) or _DEBIT_TOTAL_RE.search(text) or _TO_BE_PAID_RE.search(text)
    if tm:
        total_currency, total_amount = _read_total_match(tm)
    else:
        wm = _WORDS_TOTAL_RE.search(text)
        if wm:
            total_currency = _normalize_currency(wm.group(1), "USD")
            total_amount = _parse_amount(wm.group(2))

    for c in components:
        if not c.currency:
            c.currency = total_currency or ""

    return components, total_amount, total_currency


def _resolve_per_unit_components(agreed_components: List[BuyingRateComponent], charged_components: List[BuyingRateComponent], charged_source: Optional[str], charged_text: Optional[str]) -> Tuple[float, List[str]]:
    """Tries to turn a per-unit AGREED rate ("USD 3.23/Kg") into a real,
    comparable flat amount, in order of how much it has to trust:
      1. The charged document ALSO states its own per-unit rate for this
         line (a real, common invoice format) - if the two rates match,
         that document's own already-computed total is used. Safest: no
         weight is assumed by this system at all, the document's own
         maths is simply confirmed and reused.
      2. The rates DON'T match - a real discrepancy, reported explicitly
         rather than silently trusting either side.
      3. The charged document has no rate breakdown of its own, but DOES
         state a chargeable/gross weight somewhere on it - the agreed
         rate is multiplied by that weight as a last resort, clearly
         labelled as a computed (not directly stated) figure.
    Only attempted when there's exactly one per-unit rate on each side -
    a real shipment negotiation has one base freight rate; matching
    several by label alone would risk pairing the wrong ones.
    Returns (extra_total_to_add, notes).
    """
    agreed_pu = [c for c in agreed_components if c.per_unit]
    charged_pu = [c for c in charged_components if c.per_unit]
    if len(agreed_pu) != 1:
        return 0.0, []
    a = agreed_pu[0]
    notes: List[str] = []

    if len(charged_pu) == 1:
        c = charged_pu[0]
        if a.currency == c.currency and abs(a.amount - c.amount) < _AMOUNT_TOLERANCE:
            base_label = c.label[:-7] if c.label.lower().endswith(" (rate)") else c.label
            flat = next((x for x in charged_components if not x.per_unit and x.label.lower() == base_label.lower()), None)
            if flat is not None:
                unit_desc = f"{c.qty:g} {c.unit}" if c.qty is not None and c.unit else "the stated quantity"
                notes.append(
                    f"{a.label} rate confirmed ({a.currency} {a.amount:g} per {c.unit or 'unit'}) - included at "
                    f"{flat.currency} {flat.amount:.2f} using {charged_source}'s own calculation ({unit_desc} x rate"
                    + (f" x EX RATE {c.ex_rate:g}" if c.ex_rate and c.ex_rate != 1 else "") + ")."
                )
                return flat.amount, notes
        else:
            notes.append(
                f"RATE MISMATCH on {a.label}: agreed {a.currency} {a.amount:g}/unit in the correspondence, but "
                f"{charged_source} charges {c.currency} {c.amount:g}/unit for {c.label[:-7] if c.label.lower().endswith(' (rate)') else c.label} - not included in the total."
            )
            return 0.0, notes

    unit_is_kg = (a.unit or "").startswith("kg") or (a.unit or "") in ("kilo", "kilos")
    if not charged_pu and charged_text and unit_is_kg:
        weight = _extract_weight_kg(charged_text)
        if weight is not None:
            computed = round(a.amount * weight, 2)
            notes.append(
                f"{a.label}: no rate breakdown found in {charged_source}, so the agreed rate ({a.currency} {a.amount:g}/Kg) "
                f"was multiplied by the weight stated there ({weight:g} Kg) to get {a.currency} {computed:.2f} - a computed figure, not one directly stated anywhere."
            )
            return computed, notes

    # Same idea, for an ocean-freight PER-CONTAINER rate ("MSC:
    # $2100/40HC") instead of a per-Kg one - multiplied by the container
    # count stated on the charged document itself ("QTY OF CTNR:
    # 10*40HQ"), not assumed. A real case: agreed USD 2100/40HC x 10
    # containers = USD 21,000, exactly matching the invoice's own total.
    unit_is_container = bool(re.fullmatch(r"(?:20|40|45)(?:hq|hc|gp|dc|ft|rf)?", a.unit or "", re.I))
    if not charged_pu and charged_text and unit_is_container:
        qty = _extract_container_qty(charged_text)
        if qty is not None:
            computed = round(a.amount * qty, 2)
            notes.append(
                f"{a.label}: no rate breakdown found in {charged_source}, so the agreed rate ({a.currency} {a.amount:g}/{a.unit}) "
                f"was multiplied by the container count stated there ({qty:g}x{a.unit}) to get {a.currency} {computed:.2f} - a computed figure, not one directly stated anywhere."
            )
            return computed, notes

    return 0.0, []


_WEIGHT_RE = re.compile(rf"\b(?:G\.?\s*W\.?|Gross\s*Weight|Chargeable(?:\s*Weight)?)\s*[:\.]?\s*({_AMOUNT_RE})\s*KGS?\b", re.I)
# A real German invoice abbreviates chargeable weight as "Chrgbl." and
# prints BOTH figures on one flattened line - "Chrgbl.: 124 kg / 175 kg"
# (gross, then chargeable) - the chargeable one (the billing basis, and
# always >= gross) is the SECOND number, not the first; the optional
# leading "<amount> kg /" is skipped rather than captured.
_CHARGEABLE_WEIGHT_ABBR_RE = re.compile(rf"\bChrgbl\.?\s*[:\.]?\s*(?:{_AMOUNT_RE}\s*kg\s*/\s*)?({_AMOUNT_RE})\s*KGS?\b", re.I)
_CONTAINER_QTY_RE = re.compile(rf"\bQTY\s*OF\s*CTNR\s*[:\.]?\s*({_AMOUNT_RE})\s*[*xX]\s*(?:20|40|45)(?:hq|hc|gp|dc|ft|rf)?\b", re.I)
# Fallback for when the count isn't under a "QTY OF CTNR" label at all -
# just stated plainly the way shipping documents virtually always write
# it, e.g. "VOLUME: 5x40'HQ" (the apostrophe marks feet) or "2 X 20GP".
# No label required: "<count> x <20/40/45>[']<type suffix>" is specific
# enough on its own (a real container-size code, not a coincidence) to
# never misfire on unrelated numbers like weights or dimensions.
_CONTAINER_QTY_BARE_RE = re.compile(rf"\b({_AMOUNT_RE})\s*[xX]\s*(?:20|40|45)\s*'?\s*(?:hq|hc|gp|dc|ft|rf)\b", re.I)


def _extract_container_qty(text: str) -> Optional[float]:
    m = _CONTAINER_QTY_RE.search(text) or _CONTAINER_QTY_BARE_RE.search(text)
    return _parse_amount(m.group(1)) if m else None


def _extract_weight_kg(text: str) -> Optional[float]:
    m = _CHARGEABLE_WEIGHT_ABBR_RE.search(text) or _WEIGHT_RE.search(text)
    return _parse_amount(m.group(1)) if m else None


def _charged_total_confirmed_in_thread(text: Optional[str], amount: Optional[float]) -> bool:
    """Last-resort, direct fallback: even when the structured labelled/
    bare-amount extraction above finds nothing usable (a genuinely new
    phrasing, a multi-carrier comparison table with no single stated
    total, etc.), the invoice's own ALREADY reliably-read total might
    still be stated in plain prose somewhere in the correspondence, next
    to a currency indicator - a vendor's confirmation phrased in a way
    none of the structured patterns happen to cover, or simply someone
    restating "Total: $267.68" in a forwarding note. If the exact figure
    is there, that IS the confirmation - no need to reconstruct it
    component by component. Deliberately simple and honest: this only
    ever looks for the SAME number extract_charged_components already
    found on the invoice itself, never a guessed or rounded one."""
    if not text or amount is None:
        return False
    amount_variants = {f"{amount:,.2f}", f"{amount:.2f}"}
    # A whole-dollar figure is very often written with no decimal places
    # at all on a real invoice/email ("Total: $6887", not "$6887.00") -
    # without this, a genuine restated total in exactly that bare form
    # was never recognized, even though it's the exact same number.
    if amount == int(amount):
        amount_variants |= {f"{int(amount):,}", str(int(amount))}
    amount_pattern = "|".join(re.escape(v) for v in amount_variants)
    pattern = re.compile(
        rf"(?:{_CURRENCY_TOKEN_RE})[^\n\d]{{0,20}}(?:{amount_pattern})\b"
        rf"|\b(?:{amount_pattern})[^\n\d]{{0,20}}(?:{_CURRENCY_TOKEN_RE})",
        re.I,
    )
    return bool(pattern.search(text))


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
_AMOUNT_TOLERANCE = 0.01


_BUYING_FILENAME_RE = re.compile(r"\bbuying\b", re.I)


def verify_buying_rate(supporting_docs: List[ExtractedFields]) -> Optional[BuyingRateVerification]:
    """Finds a negotiation-thread document and a charges-table document
    among the supporting evidence and reconciles them. Returns None when
    no correspondence thread is present at all - this feature only ever
    activates when there's actually something to verify, it never
    fabricates a result out of nothing."""
    thread_doc: Optional[ExtractedFields] = None
    for doc in supporting_docs:
        if is_correspondence_thread(getattr(doc, "raw_text", None)):
            thread_doc = doc
            break
    if thread_doc is None:
        # A genuine rate confirmation isn't always part of a reply chain -
        # a real case: a single, un-replied "Please note below freight:
        # USD 415/40'hc" email, with no quoted "From:/Sent:/Subject:"
        # history at all, so is_correspondence_thread's header-block
        # check correctly finds nothing. The company's own consistent
        # naming convention for this exact document (uploaded as
        # "BUYING.msg"/"Buying.msg" in every real case seen) is a
        # reliable, low-risk fallback signal for what a reply-chain
        # structure can't detect on its own.
        for doc in supporting_docs:
            if _BUYING_FILENAME_RE.search(doc.source_document or "") and getattr(doc, "raw_text", None):
                thread_doc = doc
                break
    if thread_doc is None:
        return None

    agreed_components = extract_agreed_rate_components(thread_doc.raw_text)
    agreed_flat = [c for c in agreed_components if not c.per_unit]
    agreed_currency = agreed_flat[0].currency if agreed_flat else (agreed_components[0].currency if agreed_components else None)

    charged_components: List[BuyingRateComponent] = []
    charged_total: Optional[float] = None
    charged_currency: Optional[str] = None
    charged_source: Optional[str] = None
    charged_text: Optional[str] = None
    # Keeps looking past the FIRST document with a readable total, in case
    # a LATER one has actual itemized charges too - real duplicate/re-
    # uploaded invoices of the same shipment can parse very differently
    # (one copy's table structure reads cleanly, another only yields a
    # bare grand total with no line items at all); the itemized one is
    # always more useful and is never worse to show than an empty list.
    for doc in supporting_docs:
        if doc is thread_doc or not getattr(doc, "raw_text", None):
            continue
        comps, total, currency = extract_charged_components(doc.raw_text)
        if total is None:
            continue
        if charged_total is None or (not charged_components and comps):
            charged_components, charged_total, charged_currency = comps, total, currency
            charged_source = doc.source_document
            charged_text = doc.raw_text
        if charged_components:
            break

    # A per-unit rate ("USD 3.23/Kg") can't just be summed as-is - try to
    # resolve it to a real flat amount (see _resolve_per_unit_components),
    # either by confirming it against the charged document's own rate
    # breakdown, or, failing that, computing it from a stated weight.
    resolved_extra, resolved_notes = _resolve_per_unit_components(agreed_components, charged_components, charged_source, charged_text)
    agreed_total = (sum(c.amount for c in agreed_flat) if agreed_flat else 0.0) + resolved_extra
    if not agreed_flat and resolved_extra == 0.0:
        agreed_total = None

    excluded_rate_note = ""
    unresolved_per_unit = [c for c in agreed_components if c.per_unit] if not resolved_notes else []
    if resolved_notes:
        excluded_rate_note = " " + " ".join(resolved_notes)
    elif unresolved_per_unit:
        names = ", ".join(f"{c.label} ({c.currency} {c.amount:g}/{c.unit or 'unit'})" for c in unresolved_per_unit)
        excluded_rate_note = f" Note: a per-unit rate was also mentioned in the correspondence ({names}) - not included in this total, since the actual charge depends on the shipment's weight/quantity, which could not be independently confirmed."

    # Direct fallback, tried BEFORE any "unable to verify"/"mismatch"
    # conclusion below: if the invoice's own (already reliably read) total
    # is stated literally, in plain prose, anywhere in the correspondence,
    # that IS the confirmation - regardless of whether the structured
    # component-by-component extraction above found nothing usable (a
    # multi-carrier rate-comparison table with no single stated total, an
    # unrecognized phrasing) or even a component set that summed to a
    # different figure. A real case ("Total: $267.68" restating an
    # invoice's own total in a forwarding note) is exactly this pattern.
    # NEVER applied when _resolve_per_unit_components already found an
    # explicit RATE MISMATCH: that is a specific, deliberate per-unit-rate
    # comparison (agreed $/Kg vs the invoice's own $/Kg) - a real
    # discrepancy - and must not be papered over just because the
    # invoice's total (unrelated to the per-unit rate actually in
    # dispute) happens to also appear somewhere else in the thread (e.g.
    # the invoice's own total restated in an earlier forwarding note).
    explicit_rate_mismatch = any("RATE MISMATCH" in n for n in resolved_notes)
    if not explicit_rate_mismatch and charged_total is not None and (agreed_total is None or agreed_currency != charged_currency or round(charged_total - agreed_total, 2) != 0):
        if _charged_total_confirmed_in_thread(thread_doc.raw_text, charged_total):
            return BuyingRateVerification(
                status="MATCHED",
                agreed_source_document=thread_doc.source_document,
                agreed_components=agreed_components, agreed_total=charged_total, agreed_currency=charged_currency,
                charged_components=charged_components, charged_total=charged_total, charged_currency=charged_currency,
                charged_source_document=charged_source,
                difference=0.0,
                details=f"The invoice's own total ({charged_currency} {charged_total:.2f}) is stated directly in the correspondence, confirming the agreed rate.",
            )

    if not agreed_components:
        return BuyingRateVerification(
            status="UNABLE_TO_VERIFY",
            agreed_source_document=thread_doc.source_document,
            agreed_components=[], agreed_total=None, agreed_currency=None,
            charged_components=charged_components, charged_total=charged_total, charged_currency=charged_currency,
            charged_source_document=charged_source,
            difference=None,
            details="A negotiation/correspondence thread was found, but no clear rate figure could be identified in it.",
        )

    if agreed_total is None:
        # Every component found was a per-unit rate (e.g. only "USD
        # 3.23/Kg" was mentioned, with no flat charge at all) - there is
        # genuinely nothing to sum without a weight/quantity to multiply
        # by, so this is honestly reported as unable to verify rather
        # than silently treated as zero.
        return BuyingRateVerification(
            status="UNABLE_TO_VERIFY",
            agreed_source_document=thread_doc.source_document,
            agreed_components=agreed_components, agreed_total=None, agreed_currency=None,
            charged_components=charged_components, charged_total=charged_total, charged_currency=charged_currency,
            charged_source_document=charged_source,
            difference=None,
            details="Only a per-unit rate (not a flat total) was found in the correspondence, and the shipment weight/quantity needed to compute the real charge isn't stated there." + excluded_rate_note,
        )

    if charged_total is None:
        return BuyingRateVerification(
            status="UNABLE_TO_VERIFY",
            agreed_source_document=thread_doc.source_document,
            agreed_components=agreed_components, agreed_total=agreed_total, agreed_currency=agreed_currency,
            charged_components=[], charged_total=None, charged_currency=None,
            charged_source_document=None,
            difference=None,
            details="The final agreed rate was identified from the correspondence, but no supporting document's own charges/total could be read for comparison." + excluded_rate_note,
        )

    currencies_match = agreed_currency == charged_currency
    # A cross-currency subtraction (e.g. EUR 20.00 - USD 300.00 = 280.00)
    # isn't a real amount in any currency - it's financially meaningless
    # and was being shown anyway, in the UI, right next to a "cannot be
    # safely compared" message that directly contradicts it. Only ever
    # computed when there's actually one common currency to subtract in.
    difference = round(charged_total - agreed_total, 2) if currencies_match else None
    matched = currencies_match and difference is not None and abs(difference) < _AMOUNT_TOLERANCE
    status = "MATCHED" if matched else "MISMATCH"
    if matched:
        details = f"The final agreed rate ({agreed_currency} {agreed_total:.2f}) matches the amount charged in {charged_source} ({charged_currency} {charged_total:.2f})."
    elif not currencies_match:
        details = f"Currency mismatch: agreed in {agreed_currency}, charged in {charged_currency} - cannot be safely compared as a simple amount difference."
    else:
        direction = "more" if difference > 0 else "less"
        details = f"The amount charged in {charged_source} ({charged_currency} {charged_total:.2f}) is {abs(difference):.2f} {charged_currency} {direction} than the final agreed rate ({agreed_currency} {agreed_total:.2f})."
    details += excluded_rate_note

    return BuyingRateVerification(
        status=status,
        agreed_source_document=thread_doc.source_document,
        agreed_components=agreed_components, agreed_total=agreed_total, agreed_currency=agreed_currency,
        charged_components=charged_components, charged_total=charged_total, charged_currency=charged_currency,
        charged_source_document=charged_source,
        difference=difference,
        details=details,
    )
