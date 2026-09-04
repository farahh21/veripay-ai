"""Parses a raw .eml or Outlook .msg file into the same two things a user
currently provides by hand: the Oracle payment text (the email body) and a
set of supporting-document attachments (PDFs/images). Deliberately does
NOT try to guess "this attachment is the Oracle screenshot" - a pasted
screenshot belongs in the body as text, or should be uploaded via the
existing dedicated screenshot endpoint. Every attachment here is treated
as supporting evidence, which matches the actual common pattern: Oracle
details typed/pasted into the email body, invoices/AWBs attached as files.

.msg (Outlook's own save format - what "File > Save As" actually produces
by default, unlike .eml which most Outlook versions don't offer directly)
is converted to a standard email.message.Message via extract_msg's
asEmailMessage(), then walked with the exact same logic as a real .eml -
one parser, two entry points.
"""
import os
import re
import tempfile
from dataclasses import dataclass, field
from email import policy
from email.message import Message as LegacyMessage
from email.parser import BytesParser
from html.parser import HTMLParser
from typing import List, Optional, Union

import extract_msg

_ATTACHMENT_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff")
# Below this size, an inline image is far more likely to be a signature
# logo/icon than an actual scanned document - skip it rather than send a
# useless image through OCR (and risk it failing extraction outright).
_MIN_INLINE_IMAGE_BYTES = 5 * 1024
# A long rate-negotiation thread (dozens of quoted replies, each with its
# own bulky tracking-link-laden signature block) genuinely runs past
# 20,000 characters in real correspondence - and since this is a
# from-the-end truncation, the OLDEST message (bottom of the thread,
# where the original rate quote usually lives - exactly what Buying Rate
# verification needs) is the first thing cut off. This is still a sanity
# cap, not truly unlimited, just generous enough for a real long thread.
MAX_BODY_TEXT_CHARS = 150000


class _HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._parts: List[str] = []

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def text(self) -> str:
        return "\n".join(p for p in self._parts if p.strip())


def _html_to_text(html_content: str) -> str:
    parser = _HTMLTextExtractor()
    try:
        parser.feed(html_content)
    except Exception:
        return html_content
    return parser.text()


_LONE_SURROGATE_RE = re.compile("[\ud800-\udfff]")


def _strip_lone_surrogates(text: str) -> str:
    """A real .msg (converted via extract_msg's internal decoding of a
    mis-encoded body) can hand back a Python str containing lone
    surrogate code points - invisible in normal use, but a guaranteed
    UnicodeEncodeError the moment this text is written to a file, logged,
    or JSON-serialized in the API response. errors="replace" on decode
    doesn't catch this (the surrogate is already IN the string by then,
    not an invalid byte sequence being decoded), and an encode/decode
    round-trip isn't reliable either - Python's own codec can be lenient
    about passing a surrogate straight through. Matching the code point
    range directly is the one approach that's actually guaranteed to
    catch it."""
    return _LONE_SURROGATE_RE.sub("�", text)


# Some real signature blocks (an anti-scraping technique some corporate
# mail signatures use to defeat naive email/phone harvesters) sprinkle
# invisible Unicode characters INSIDE otherwise-normal text/numbers - a
# real case had a HAIR SPACE (U+200A) injected right inside a decimal
# number ("USD: 1." + HAIR SPACE + "50/KG") and inside an email address
# ("roheel." + HAIR SPACE + "omer@" + HAIR SPACE + "momentum.com"). These
# render as ordinary, unbroken text to a human but silently break any
# regex expecting a contiguous number or word - "1.50" was read as just
# "1", losing the ".50" entirely. Since these characters are all
# genuinely ZERO/near-zero width by design, removing them outright (not
# replacing with a real space) is what actually reconstructs the
# intended text. Built from explicit code points, not literal characters
# in this source file, so there is no ambiguity about what is matched.
_INVISIBLE_OBFUSCATION_CODEPOINTS = [
    0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD,  # true zero-width: space, joiners, word joiner, BOM, soft hyphen
    0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200A,  # en/em/hair/thin space variants
    0x202F, 0x205F, 0x3000,  # narrow no-break / medium mathematical / ideographic space
]
_INVISIBLE_OBFUSCATION_CHARS_RE = re.compile("[" + "".join(chr(c) for c in _INVISIBLE_OBFUSCATION_CODEPOINTS) + "]")


def _strip_invisible_obfuscation_chars(text: str) -> str:
    return _INVISIBLE_OBFUSCATION_CHARS_RE.sub("", text)


# A handful of byte values (0x81, 0x8D, 0x8F, 0x90, 0x9D) have no cp1252
# mapping at all and are skipped; every other 0x80-0xFF byte decodes to
# exactly one character under cp1252.
_CP1252_UNDEFINED_BYTES = {0x81, 0x8D, 0x8F, 0x90, 0x9D}
_CP1252_DECODABLE_CHARS = "".join(sorted(
    bytes([b]).decode("cp1252") for b in range(0x80, 0x100) if b not in _CP1252_UNDEFINED_BYTES
))
_MOJIBAKE_SPAN_RE = re.compile(f"[{re.escape(_CP1252_DECODABLE_CHARS)}]{{2,}}")


def _repair_mojibake(text):
    """extract_msg's own internal MIME charset labelling can be wrong for
    one nested/quoted leg of a forwarded thread (a real case: a Chinese
    vendor's signature tagline and a restated invoice total were
    genuinely UTF-8 in the original .msg, but extract_msg declared or
    decoded that part as cp1252/Windows-1252 anyway) - the bytes are
    correct, only the codec used to turn them into a Python str was
    wrong, producing unmistakable multi-character garbage in place of
    each real character.

    A WHOLE-STRING encode(cp1252)/decode(utf-8) round-trip is NOT safe
    here - a real thread mixes genuinely correct Chinese text (which
    can't survive a cp1252 round-trip at all) together with the mojibake
    spans in the SAME document, so one single failure anywhere aborts
    the fix for the ENTIRE text. Instead, only maximal RUNS of 2+
    characters that are themselves cp1252-decodable (Latin-1 supplement
    plus cp1252's specific 0x80-0x9F additions - never true, unrelated
    prose, which is almost always plain ASCII or genuine wide-range
    Unicode) are attempted, each independently - a real, unaffected run
    of ASCII text is untouched, and a run that fails its own round-trip
    is simply left as it was rather than raising for the whole document."""
    def _fix_span(m):
        span = m.group(0)
        try:
            return span.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return span
    return _MOJIBAKE_SPAN_RE.sub(_fix_span, text)


def _decoded_text(part) -> Optional[str]:
    """get_payload(decode=True) + manual charset decoding, rather than
    the more modern .get_content() - works uniformly whether `part` came
    from BytesParser(policy=policy.default) (a real .eml) OR from
    extract_msg's asEmailMessage() (a converted .msg), which builds
    plain legacy email.mime.* objects that don't support .get_content()
    at all."""
    try:
        payload = part.get_payload(decode=True)
    except Exception:
        return None
    if not payload:
        return None
    charset = part.get_content_charset() or "utf-8"
    try:
        text = payload.decode(charset, errors="replace")
    except (LookupError, TypeError):
        text = payload.decode("utf-8", errors="replace")
    return _strip_invisible_obfuscation_chars(_strip_lone_surrogates(_repair_mojibake(text)))


@dataclass
class EmailAttachment:
    filename: str
    content: bytes
    content_type: str


@dataclass
class ParsedEmail:
    body_text: str
    attachments: List[EmailAttachment] = field(default_factory=list)
    other_attachment_names: List[str] = field(default_factory=list)
    nested_email_attachments: List[EmailAttachment] = field(default_factory=list)
    subject: Optional[str] = None


_NESTED_EMAIL_EXTENSIONS = (".msg", ".eml")


def _parse_message(msg: Union[LegacyMessage, object]) -> ParsedEmail:
    """Shared walker for both a real email.message.Message (.eml) and an
    extract_msg-converted equivalent (.msg) - from here on they're the
    same shape and get identical treatment."""
    plain_text: Optional[str] = None
    html_text: Optional[str] = None
    attachments: List[EmailAttachment] = []
    other_attachment_names: List[str] = []
    nested_email_attachments: List[EmailAttachment] = []

    for part in msg.walk():
        if part.is_multipart():
            continue
        content_type = part.get_content_type()
        filename = part.get_filename()
        disposition = part.get_content_disposition()  # "attachment", "inline", or None

        # A genuine body part never has a filename - a text/plain or
        # text/html part that DOES have one is an ATTACHED text file (a
        # nested "Notification Detail.html" copy, say), not the email's
        # own body, and must never be mistaken for it even when the real
        # body is HTML-only and this part would otherwise look like a
        # plausible fallback.
        if filename is None:
            if content_type == "text/plain" and plain_text is None:
                plain_text = _decoded_text(part)
            elif content_type == "text/html" and html_text is None:
                html_text = _decoded_text(part)
            continue

        lower = filename.lower()
        if lower.endswith(_ATTACHMENT_EXTENSIONS):
            try:
                payload = part.get_payload(decode=True)
            except Exception:
                payload = None
            if payload and not (disposition == "inline" and len(payload) < _MIN_INLINE_IMAGE_BYTES):
                attachments.append(EmailAttachment(filename=filename, content=payload, content_type=content_type))
                continue
        if lower.endswith(_NESTED_EMAIL_EXTENSIONS):
            # A forwarded negotiation thread (e.g. a "BUYING.msg" rate
            # correspondence) commonly arrives as its OWN nested email
            # attachment rather than a PDF - its body text is exactly
            # what Buying Rate verification needs, so it's kept as raw
            # bytes for the caller to parse with parse_msg/parse_eml,
            # not just noted as a skipped filename.
            try:
                payload = part.get_payload(decode=True)
            except Exception:
                payload = None
            if payload:
                nested_email_attachments.append(EmailAttachment(filename=filename, content=payload, content_type=content_type))
                continue
        # Present in the email but not a type this system extracts
        # fields from (e.g. a .html copy of the notification body) -
        # tracked so the user can SEE it was noticed and intentionally
        # skipped, not silently dropped.
        other_attachment_names.append(filename)

    if plain_text and plain_text.strip():
        body_text = plain_text
    elif html_text:
        body_text = _html_to_text(html_text)
    else:
        body_text = ""

    body_text = body_text.strip()[:MAX_BODY_TEXT_CHARS]

    return ParsedEmail(
        body_text=body_text, attachments=attachments,
        other_attachment_names=other_attachment_names,
        nested_email_attachments=nested_email_attachments, subject=msg.get("Subject"),
    )


def parse_eml(file_bytes: bytes) -> ParsedEmail:
    msg = BytesParser(policy=policy.default).parsebytes(file_bytes)
    return _parse_message(msg)


def parse_msg(file_bytes: bytes) -> ParsedEmail:
    """extract_msg needs a real file path (it reads the OLE compound-file
    structure directly), so the bytes are written to a temp file first
    and removed again once parsed."""
    fd, tmp_path = tempfile.mkstemp(suffix=".msg")
    os.close(fd)
    try:
        with open(tmp_path, "wb") as f:
            f.write(file_bytes)
        msg_file = extract_msg.Message(tmp_path)
        try:
            converted = msg_file.asEmailMessage()
        finally:
            msg_file.close()
        return _parse_message(converted)
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
