import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.models.payment import CaseDocument, CaseHistory, PaymentCase
from app.models.user import User
from app.models.vendor_alias import VendorAlias
from app.routers.auth import get_current_user
from app.schemas.payment import (
    CaseCreateRequest,
    CaseListItemResponse,
    DashboardMetrics,
    DecisionRequest,
    DocumentResponse,
    ExtractedFields,
    HistoryItemResponse,
    OracleTextRequest,
    PaymentCaseResponse,
    VerificationSummary,
)
from app.services.document_parser import parse_oracle_document, parse_oracle_document_from_text, parse_supporting_document
from app.services.email_parser import parse_eml, parse_msg
from app.services.pdf_extractor import analyze_pdf, extract_image
from app.services.verification import normalize_vendor_alias_map, verify_case

router = APIRouter(prefix="/cases", tags=["Cases"])

BASE_UPLOADS = Path(os.environ.get("FINANCE_AI_UPLOADS_DIR") or "uploads/cases")
BASE_UPLOADS.mkdir(parents=True, exist_ok=True)


CASE_RETENTION_LIMIT = 15


def _enforce_case_retention(db: Session, limit: int = CASE_RETENTION_LIMIT) -> None:
    """Keep only the most recent `limit` cases in Payment Cases - once Audit
    approves a case, older cases fall off the bottom rather than piling up
    indefinitely."""
    overflow = (
        db.query(PaymentCase)
        .order_by(PaymentCase.created_at.desc())
        .offset(limit)
        .all()
    )
    for old_case in overflow:
        case_dir = BASE_UPLOADS / old_case.id
        if case_dir.exists():
            shutil.rmtree(case_dir, ignore_errors=True)
        db.delete(old_case)
    if overflow:
        db.commit()


def get_case_subdir(case_id: str, kind: str) -> Path:
    """kind is 'oracle' or 'supporting' -> uploads/cases/<case_id>/<kind>/"""
    case_path = BASE_UPLOADS / case_id / kind
    case_path.mkdir(parents=True, exist_ok=True)
    return case_path


def add_history(db: Session, case_id: str, action: str, role: str = "System", user_name: str = "System", remarks: str = ""):
    db.add(CaseHistory(case_id=case_id, action=action, role=role, user_name=user_name, remarks=remarks, timestamp=datetime.now(timezone.utc)))


def get_case_or_404(db: Session, case_id: str) -> PaymentCase:
    case = db.query(PaymentCase).filter(PaymentCase.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found. It may have been deleted, or the link is out of date.")
    return case


def reset_verification_and_approvals(case: PaymentCase, reason: str, db: Session) -> None:
    """Called whenever the evidence for a case changes after it was already
    verified/approved - old results and decisions must not remain valid."""
    was_settled = bool(case.verification_results) or case.finance_status != "Pending" or case.audit_status != "Pending"
    case.verification_results = None
    case.ai_score = 0.0
    case.finance_status = "Pending"
    case.finance_remarks = ""
    case.finance_decided_at = None
    case.finance_user = None
    case.audit_status = "Pending"
    case.audit_remarks = ""
    case.audit_decided_at = None
    case.audit_user = None
    if was_settled:
        add_history(db, case.id, action="Case Reset", role="System", user_name="System", remarks=reason)


def run_extraction(dest_path: Path, is_oracle: bool, filename: str):
    """Runs text/table/word-position extraction and field parsing in a
    single pass over the file, converting any unexpected failure into a
    clean, user-facing error message."""
    try:
        analysis = analyze_pdf(str(dest_path), need_positional=not is_oracle)
    except Exception:
        raise HTTPException(status_code=422, detail=f"'{filename}' could not be opened. The file may be corrupted or not a valid PDF.")

    extraction = analysis.extraction
    if extraction.error:
        raise HTTPException(status_code=422, detail=f"'{filename}' could not be opened. The file may be corrupted or not a valid PDF.")

    if not extraction.has_text:
        raise HTTPException(
            status_code=422,
            detail=f"'{filename}' has no readable content, even after automatic OCR. It may be a blank page, a very low-quality scan, or a non-document PDF."
        )

    try:
        if is_oracle:
            fields = parse_oracle_document(extraction.text, analysis.tables)
        else:
            fields = parse_supporting_document(extraction.text, analysis.tables, filename, used_ocr=extraction.used_ocr, positional_pairs=analysis.positional_pairs)
    except Exception:
        raise HTTPException(status_code=422, detail=f"'{filename}' was read, but its contents could not be interpreted. Please check the file and try again.")

    fields.requires_ocr = extraction.used_ocr
    fields.ocr_low_confidence = extraction.ocr_low_confidence
    fields.raw_text = extraction.text
    return fields, extraction


def _create_case_row(db: Session, notes: Optional[str]) -> PaymentCase:
    case_id = f"CASE-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    new_case = PaymentCase(
        id=case_id,
        case_number=case_id,
        status="Draft",
        ai_score=0.0,
        finance_status="Pending",
        audit_status="Pending",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(new_case)
    db.commit()

    add_history(db, case_id, action="Case Created", role="User", user_name="User", remarks=notes or "New verification case initiated.")
    db.commit()
    db.refresh(new_case)
    return new_case


@router.post("", response_model=PaymentCaseResponse)
def create_case(req: Optional[CaseCreateRequest] = None, db: Session = Depends(get_db)):
    return _create_case_row(db, req.notes if req else None)


@router.post("/from-email", response_model=PaymentCaseResponse)
async def create_case_from_email(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """One-step case creation from a saved email file (.eml or Outlook
    .msg): the email body becomes the Oracle payment text (run through the
    exact same parser as pasted text) and every PDF attachment becomes a
    supporting document (run through the exact same parser as a direct
    upload) - then verification runs automatically if both sides were
    found. Deliberately does not try to guess which attachment might be an
    Oracle screenshot; every attachment is treated as supporting evidence,
    since the Oracle details are expected to be typed/pasted into the
    email body itself."""
    filename_lower = (file.filename or "").lower()
    if not filename_lower.endswith((".eml", ".msg")):
        raise HTTPException(status_code=400, detail="Please upload a saved email file (.eml or Outlook .msg) - use 'Save As' on the email in your mail client first.")

    raw_bytes = await file.read()
    try:
        parsed = parse_msg(raw_bytes) if filename_lower.endswith(".msg") else parse_eml(raw_bytes)
    except Exception:
        raise HTTPException(status_code=422, detail="This email file could not be parsed. It may be corrupted or not a standard email export.")

    if not parsed.body_text and not parsed.attachments:
        raise HTTPException(status_code=400, detail="This email has no readable body text and no supporting attachments.")

    notes = f"Created from email: {parsed.subject}" if parsed.subject else "Created from email."
    case = _create_case_row(db, notes)
    case_id = case.id

    if parsed.body_text:
        try:
            fields = parse_oracle_document_from_text(parsed.body_text)
        except Exception:
            fields = None
        if fields:
            fields.requires_ocr = False
            fields.ocr_low_confidence = False
            oracle_dir = get_case_subdir(case_id, "oracle")
            text_path = oracle_dir / "email_body_oracle_text.txt"
            text_path.write_text(parsed.body_text, encoding="utf-8")
            _apply_oracle_fields(
                db, case, case_id, fields, source="text", file_name=file.filename, file_path=str(text_path),
                file_size=len(parsed.body_text.encode("utf-8")), used_ocr=False, ocr_low_confidence=False,
                raw_text=parsed.body_text, history_remarks=f"Oracle data extracted from the body of email '{file.filename}'.",
            )

    supporting_dir = get_case_subdir(case_id, "supporting")
    supporting_extracted_list: List[dict] = []
    attached_names: List[str] = []
    skipped_names: List[str] = list(parsed.other_attachment_names)
    for att in parsed.attachments:
        if not att.filename.lower().endswith(".pdf"):
            # Image attachments aren't supported as supporting evidence
            # yet (only PDFs are) - noted in history rather than silently
            # dropped, so it's clear why an attachment didn't show up.
            skipped_names.append(att.filename)
            continue
        try:
            extracted_dict = _store_supporting_pdf_bytes(db, case_id, supporting_dir, att.filename, att.content)
            supporting_extracted_list.append(extracted_dict)
            attached_names.append(att.filename)
        except HTTPException:
            skipped_names.append(att.filename)

    for att in parsed.nested_email_attachments:
        # A forwarded rate-negotiation thread commonly arrives as its own
        # nested .msg/.eml (e.g. "BUYING.msg") rather than a PDF - this is
        # exactly what Buying Rate verification looks for.
        try:
            extracted_dicts = _store_supporting_correspondence_bytes(db, case_id, supporting_dir, att.filename, att.content)
            supporting_extracted_list.extend(extracted_dicts)
            attached_names.append(att.filename)
        except HTTPException:
            skipped_names.append(att.filename)

    if supporting_extracted_list:
        case.supporting_extracted_data = json.dumps(supporting_extracted_list)
        case.status = "Verification Pending"
        case.updated_at = datetime.now(timezone.utc)
        add_history(
            db, case_id, action="Supporting Documents Uploaded", role="User", user_name="User",
            remarks=f"Extracted {len(attached_names)} attachment(s) from email: {', '.join(attached_names)}.",
        )
    if skipped_names:
        add_history(
            db, case_id, action="Attachments Skipped", role="System", user_name="System",
            remarks=f"{len(skipped_names)} attachment(s) were in the email but not used as supporting documents (not a readable PDF): {', '.join(skipped_names)}.",
        )
    db.commit()

    case = get_case_or_404(db, case_id)
    if case.oracle_extracted_data and case.supporting_extracted_data:
        try:
            _verify_and_store(db, case, case_id)
        except HTTPException:
            pass

    return get_case(case_id, db)


@router.get("", response_model=List[CaseListItemResponse])
def get_all_cases(db: Session = Depends(get_db)):
    cases = db.query(PaymentCase).order_by(PaymentCase.created_at.desc()).all()
    return [
        CaseListItemResponse(
            id=c.id, case_number=c.case_number, vendor_name=c.vendor_name, request_number=c.request_number,
            invoice_number=c.invoice_number,
            invoice_amount=c.invoice_amount, currency=c.currency, status=c.status, ai_score=c.ai_score,
            finance_status=c.finance_status, audit_status=c.audit_status, created_at=c.created_at,
            updated_at=c.updated_at, documents_count=len(c.documents),
        )
        for c in cases
    ]


@router.get("/metrics", response_model=DashboardMetrics)
def get_dashboard_metrics(db: Session = Depends(get_db)):
    cases = db.query(PaymentCase).all()
    return DashboardMetrics(
        total_cases=len(cases),
        pending_verification=sum(1 for c in cases if c.status in ["Draft", "Verification Pending"]),
        pending_finance=sum(1 for c in cases if c.status in ["Verified", "Needs Review"] and c.finance_status == "Pending"),
        pending_audit=sum(1 for c in cases if c.finance_status == "Approved" and c.audit_status == "Pending"),
        verified_cases=sum(1 for c in cases if c.status in ["Verified", "Finance Approved", "Audit Approved"]),
        rejected_cases=sum(1 for c in cases if c.status in ["Finance Rejected", "Audit Rejected"]),
        total_amount_verified=round(sum(c.invoice_amount or 0.0 for c in cases if c.status in ["Verified", "Finance Approved", "Audit Approved"]), 2),
    )


def build_case_response(case: PaymentCase) -> PaymentCaseResponse:
    oracle_extracted = json.loads(case.oracle_extracted_data) if case.oracle_extracted_data else None
    supporting_extracted = json.loads(case.supporting_extracted_data) if case.supporting_extracted_data else None
    verification_res = json.loads(case.verification_results) if case.verification_results else None

    docs_resp = [
        DocumentResponse(
            id=d.id, case_id=d.case_id, file_name=d.file_name, file_type=d.file_type, file_size=d.file_size,
            used_ocr=bool(d.used_ocr), ocr_low_confidence=bool(d.ocr_low_confidence), document_type=d.document_type,
            uploaded_at=d.uploaded_at, extracted_data=json.loads(d.extracted_data) if d.extracted_data else None,
        )
        for d in sorted(case.documents, key=lambda x: x.uploaded_at)
    ]
    hist_resp = [
        HistoryItemResponse(id=h.id, case_id=h.case_id, timestamp=h.timestamp, action=h.action, role=h.role, user_name=h.user_name, remarks=h.remarks)
        for h in case.history
    ]

    return PaymentCaseResponse(
        id=case.id, case_number=case.case_number, vendor_name=case.vendor_name, branch_location=case.branch_location,
        request_number=case.request_number,
        invoice_number=case.invoice_number, invoice_amount=case.invoice_amount, currency=case.currency,
        invoice_date=case.invoice_date, due_date=case.due_date, exchange_rate=case.exchange_rate,
        mawb_mbl=case.mawb_mbl, hawb_hbl=case.hawb_hbl, job_number=case.job_number,
        status=case.status, ai_score=case.ai_score,
        oracle_document_name=case.oracle_document_name, oracle_source=case.oracle_source, oracle_extracted_data=oracle_extracted,
        supporting_extracted_data=supporting_extracted, verification_results=verification_res,
        finance_status=case.finance_status, finance_remarks=case.finance_remarks,
        finance_decided_at=case.finance_decided_at, finance_user=case.finance_user,
        audit_status=case.audit_status, audit_remarks=case.audit_remarks,
        audit_decided_at=case.audit_decided_at, audit_user=case.audit_user,
        created_at=case.created_at, updated_at=case.updated_at,
        documents=docs_resp, history=hist_resp,
    )


@router.get("/{case_id}", response_model=PaymentCaseResponse)
def get_case(case_id: str, db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)
    return build_case_response(case)


def _apply_oracle_fields(
    db: Session,
    case: PaymentCase,
    case_id: str,
    fields: ExtractedFields,
    *,
    source: str,
    file_name: str,
    file_path: str,
    file_size: int,
    used_ocr: bool,
    ocr_low_confidence: bool,
    raw_text: str,
    history_remarks: str,
) -> None:
    """Shared by all three Oracle input methods (PDF / pasted text /
    screenshot) - once extraction produces an ExtractedFields object, every
    source is stored and reset identically. The verification engine never
    sees or cares which source was used."""
    if not fields.request_number:
        # Oracle's own notification email names itself after its request
        # number - "Action Required 202609008 Your Approval is Required
        # ..." / "For Your Information 202607072 Payment Request has been
        # Approved ..." - a reliable fallback independent of whatever the
        # body text's own layout happened to be, seen on essentially every
        # real case regardless of how the Oracle data was supplied.
        m = re.search(r"\b(\d{6,12})\b", file_name)
        if m:
            fields.request_number = m.group(1)

    existing_oracle = db.query(CaseDocument).filter(CaseDocument.case_id == case_id, CaseDocument.file_type == "oracle").first()
    if existing_oracle:
        old_path = Path(existing_oracle.file_path)
        if old_path.exists() and str(old_path) != file_path:
            old_path.unlink(missing_ok=True)
        db.delete(existing_oracle)

    doc_entry = CaseDocument(
        id=f"DOC-ORACLE-{uuid.uuid4().hex[:6].upper()}", case_id=case_id, file_name=file_name,
        file_path=file_path, file_type="oracle", file_size=file_size,
        used_ocr=1 if used_ocr else 0, ocr_low_confidence=1 if ocr_low_confidence else 0,
        document_type="oracle_payment_request", extracted_data=json.dumps(fields.model_dump()),
        raw_text=raw_text, uploaded_at=datetime.now(timezone.utc),
    )
    db.add(doc_entry)

    case.oracle_document_name = file_name
    case.oracle_document_path = file_path
    case.oracle_source = source
    case.oracle_extracted_data = json.dumps(fields.model_dump())
    case.vendor_name = fields.vendor_name
    case.request_number = fields.request_number
    case.branch_location = fields.branch_location
    case.invoice_number = fields.invoice_number
    case.invoice_amount = fields.invoice_amount
    case.currency = fields.currency
    case.invoice_date = fields.invoice_date
    case.due_date = fields.due_date
    case.exchange_rate = fields.exchange_rate
    case.mawb_mbl = fields.mawb_mbl
    case.hawb_hbl = fields.hawb_hbl
    case.job_number = fields.job_number
    case.status = "Verification Pending"
    case.updated_at = datetime.now(timezone.utc)

    reset_verification_and_approvals(case, "Oracle information was replaced; previous verification and approvals no longer apply.", db)
    add_history(db, case_id, action="Oracle Document Uploaded", role="User", user_name="User", remarks=history_remarks)


@router.post("/{case_id}/oracle-document", response_model=PaymentCaseResponse)
async def upload_oracle_document(case_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported. Upload the Oracle payment document exactly as exported.")

    case_dir = get_case_subdir(case_id, "oracle")
    dest_path = case_dir / file.filename
    with dest_path.open("wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    file_size = dest_path.stat().st_size

    fields, extraction = run_extraction(dest_path, is_oracle=True, filename=file.filename)

    ocr_note = " (OCR was used to read this document)" if extraction.used_ocr else ""
    _apply_oracle_fields(
        db, case, case_id, fields, source="pdf", file_name=file.filename, file_path=str(dest_path),
        file_size=file_size, used_ocr=extraction.used_ocr, ocr_low_confidence=extraction.ocr_low_confidence,
        raw_text=extraction.text, history_remarks=f"Uploaded PDF '{file.filename}'{ocr_note}.",
    )
    db.commit()
    return get_case(case_id, db)


@router.post("/{case_id}/oracle-text", response_model=PaymentCaseResponse)
def submit_oracle_text(case_id: str, payload: OracleTextRequest, db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Pasted Oracle text is empty.")
    if len(text) > 20000:
        raise HTTPException(status_code=400, detail="Pasted Oracle text is too long. Please paste only the payment request details.")

    try:
        fields = parse_oracle_document_from_text(text)
    except Exception:
        raise HTTPException(status_code=422, detail="The pasted Oracle text could not be interpreted.")
    fields.requires_ocr = False
    fields.ocr_low_confidence = False

    case_dir = get_case_subdir(case_id, "oracle")
    text_path = case_dir / "pasted_oracle_text.txt"
    text_path.write_text(text, encoding="utf-8")

    _apply_oracle_fields(
        db, case, case_id, fields, source="text", file_name="Pasted Oracle Text", file_path=str(text_path),
        file_size=len(text.encode("utf-8")), used_ocr=False, ocr_low_confidence=False,
        raw_text=text, history_remarks="Oracle data entered as pasted text.",
    )
    db.commit()
    return get_case(case_id, db)


@router.post("/{case_id}/oracle-image", response_model=PaymentCaseResponse)
async def upload_oracle_image(case_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)

    allowed_ext = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff")
    if not file.filename or not file.filename.lower().endswith(allowed_ext):
        raise HTTPException(status_code=400, detail="Only image files (PNG, JPG, JPEG, WEBP, BMP, TIFF) are supported for a screenshot upload.")

    case_dir = get_case_subdir(case_id, "oracle")
    dest_path = case_dir / file.filename
    with dest_path.open("wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    file_size = dest_path.stat().st_size

    try:
        analysis = extract_image(str(dest_path))
    except Exception:
        raise HTTPException(status_code=422, detail=f"'{file.filename}' could not be opened. The file may be corrupted or not a valid image.")
    extraction = analysis.extraction
    if extraction.error:
        raise HTTPException(status_code=422, detail=f"'{file.filename}' could not be opened. The file may be corrupted or not a valid image.")
    if not extraction.has_text:
        raise HTTPException(status_code=422, detail=f"'{file.filename}' has no readable text, even after OCR. Try a clearer screenshot, or use PDF upload / paste text instead.")

    try:
        # Positional pairs come from Tesseract's own word bounding boxes
        # (never flattened to plain text first) and take priority; the
        # pattern-based text parser fills in anything positional missed.
        fields = ExtractedFields()
        for key, value in analysis.positional_pairs.items():
            setattr(fields, key, value)
        text_fields = parse_oracle_document_from_text(extraction.text)
        for attr in ExtractedFields.model_fields:
            if getattr(fields, attr, None) in (None, "") and getattr(text_fields, attr, None) not in (None, ""):
                setattr(fields, attr, getattr(text_fields, attr))
    except Exception:
        raise HTTPException(status_code=422, detail=f"'{file.filename}' was read, but its contents could not be interpreted.")
    fields.requires_ocr = True
    fields.ocr_low_confidence = extraction.ocr_low_confidence

    confidence_note = " - LOW OCR CONFIDENCE, please review extracted values carefully" if extraction.ocr_low_confidence else ""
    _apply_oracle_fields(
        db, case, case_id, fields, source="image", file_name=file.filename, file_path=str(dest_path),
        file_size=file_size, used_ocr=True, ocr_low_confidence=extraction.ocr_low_confidence,
        raw_text=extraction.text, history_remarks=f"Uploaded screenshot '{file.filename}' (OCR){confidence_note}.",
    )
    db.commit()
    return get_case(case_id, db)


def _store_supporting_pdf_bytes(db: Session, case_id: str, case_dir: Path, filename: str, content: bytes) -> dict:
    """Writes one supporting PDF's bytes to disk, extracts its fields, and
    stores the CaseDocument row. Returns the extracted fields as a dict.
    Shared by direct multi-file upload and .eml attachment processing -
    both ultimately just have a filename and a blob of bytes."""
    dest_path = case_dir / filename
    dest_path.write_bytes(content)
    file_size = dest_path.stat().st_size

    fields, extraction = run_extraction(dest_path, is_oracle=False, filename=filename)
    extracted_dict = fields.model_dump()

    doc_entry = CaseDocument(
        id=f"DOC-SUP-{uuid.uuid4().hex[:6].upper()}", case_id=case_id, file_name=filename,
        file_path=str(dest_path), file_type="supporting", file_size=file_size,
        used_ocr=1 if extraction.used_ocr else 0, ocr_low_confidence=1 if extraction.ocr_low_confidence else 0,
        document_type=fields.document_type, extracted_data=json.dumps(extracted_dict),
        raw_text=extraction.text, uploaded_at=datetime.now(timezone.utc),
    )
    db.add(doc_entry)
    return extracted_dict


def _store_supporting_correspondence_bytes(db: Session, case_id: str, case_dir: Path, filename: str, content: bytes) -> List[dict]:
    """Stores a nested email correspondence (.msg/.eml) - e.g. a forwarded
    rate-negotiation thread - as a supporting document, AND every PDF it
    has attached (a real, common pattern: the final reply literally says
    "Please find the attached DN" - the debit note with the actual
    charged rate is INSIDE this email, not a separate top-level
    attachment). The correspondence's own body text becomes its raw_text,
    which is what Buying Rate verification reads to reconstruct the
    agreed rate; each attached PDF is stored exactly like any other
    supporting document, so its own invoice number/amount/charges are
    extracted and compared normally. Returns one dict per document
    stored (the correspondence itself, plus one per PDF attachment)."""
    dest_path = case_dir / filename
    dest_path.write_bytes(content)
    file_size = dest_path.stat().st_size

    try:
        parsed = parse_msg(content) if filename.lower().endswith(".msg") else parse_eml(content)
    except Exception:
        raise HTTPException(status_code=422, detail=f"'{filename}' could not be parsed as an email.")

    body_text = parsed.body_text or ""
    fields = parse_supporting_document(body_text, [], filename, used_ocr=False, positional_pairs={})
    fields.raw_text = body_text
    extracted_dict = fields.model_dump()

    doc_entry = CaseDocument(
        id=f"DOC-SUP-{uuid.uuid4().hex[:6].upper()}", case_id=case_id, file_name=filename,
        file_path=str(dest_path), file_type="supporting", file_size=file_size,
        used_ocr=0, ocr_low_confidence=0,
        document_type=fields.document_type, extracted_data=json.dumps(extracted_dict),
        raw_text=body_text, uploaded_at=datetime.now(timezone.utc),
    )
    db.add(doc_entry)
    results = [extracted_dict]

    for att in parsed.attachments:
        if not att.filename.lower().endswith(".pdf"):
            continue
        try:
            results.append(_store_supporting_pdf_bytes(db, case_id, case_dir, att.filename, att.content))
        except HTTPException:
            pass

    return results


@router.post("/{case_id}/supporting-documents", response_model=PaymentCaseResponse)
async def upload_supporting_documents(case_id: str, files: List[UploadFile] = File(...), db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)
    if not files:
        raise HTTPException(status_code=400, detail="No supporting documents provided.")

    case_dir = get_case_subdir(case_id, "supporting")
    supporting_extracted_list: List[dict] = []
    if case.supporting_extracted_data:
        try:
            supporting_extracted_list = json.loads(case.supporting_extracted_data)
        except Exception:
            supporting_extracted_list = []

    uploaded_names = []
    for file in files:
        if not file.filename:
            continue
        lower = file.filename.lower()
        content = await file.read()
        if lower.endswith(".pdf"):
            supporting_extracted_list.append(_store_supporting_pdf_bytes(db, case_id, case_dir, file.filename, content))
        elif lower.endswith((".msg", ".eml")):
            # A rate-negotiation correspondence thread (e.g. a "BUYING.msg"
            # export) is a supporting document too, just not a PDF one -
            # Buying Rate verification specifically looks for this shape.
            # It may also have its own PDF attached (a real pattern: "Please
            # find the attached DN") - stored as its own document too.
            supporting_extracted_list.extend(_store_supporting_correspondence_bytes(db, case_id, case_dir, file.filename, content))
        else:
            continue
        uploaded_names.append(file.filename)

    if not uploaded_names:
        raise HTTPException(status_code=400, detail="No valid PDF, .msg, or .eml files were found in the upload.")

    case.supporting_extracted_data = json.dumps(supporting_extracted_list)
    case.status = "Verification Pending"
    case.updated_at = datetime.now(timezone.utc)

    reset_verification_and_approvals(case, "New supporting document(s) uploaded; previous verification and approvals no longer apply.", db)

    add_history(db, case_id, action="Supporting Documents Uploaded", role="User", user_name="User", remarks=f"Uploaded {len(uploaded_names)} file(s): {', '.join(uploaded_names)}.")
    db.commit()
    return get_case(case_id, db)


def _verify_and_store(db: Session, case: PaymentCase, case_id: str) -> VerificationSummary:
    if not case.oracle_extracted_data:
        raise HTTPException(status_code=400, detail="Upload the Oracle payment document before running verification.")

    supporting_data_list: List[ExtractedFields] = []
    if case.supporting_extracted_data:
        supporting_data_list = [ExtractedFields(**item) for item in json.loads(case.supporting_extracted_data)]
    if not supporting_data_list:
        raise HTTPException(status_code=400, detail="Upload at least one supporting document before running verification.")

    oracle_data = ExtractedFields(**json.loads(case.oracle_extracted_data))
    alias_rows = db.query(VendorAlias.alias_name, VendorAlias.canonical_name).all()
    vendor_aliases = normalize_vendor_alias_map(alias_rows)
    summary: VerificationSummary = verify_case(
        oracle_data, supporting_data_list, oracle_source_name=case.oracle_document_name, vendor_aliases=vendor_aliases,
    )

    case.verification_results = json.dumps(summary.model_dump())
    case.ai_score = summary.score
    case.status = "Needs Review" if summary.overall_status == "NEEDS_REVIEW" else "Verified"
    case.finance_status = "Pending"
    case.audit_status = "Pending"
    case.updated_at = datetime.now(timezone.utc)

    add_history(
        db, case_id, action="AI Verification Completed", role="System", user_name="AI Engine",
        remarks=f"Score: {summary.score}% - Matched: {summary.matched}, Mismatches: {summary.mismatched}, Missing: {summary.missing}, Needs Review: {summary.needs_review}, N/A: {summary.na_count}.",
    )
    if summary.mismatched > 0:
        add_history(db, case_id, action="Mismatch Detected", role="System", user_name="AI Engine", remarks="; ".join(summary.mismatches))
    if summary.missing > 0:
        add_history(db, case_id, action="Missing Item Detected", role="System", user_name="AI Engine", remarks="; ".join(summary.missing_items))
    if summary.needs_review > 0:
        add_history(db, case_id, action="Needs Review Flagged", role="System", user_name="AI Engine", remarks="; ".join(summary.needs_review_items))

    db.commit()
    return summary


@router.post("/{case_id}/verify", response_model=PaymentCaseResponse)
def run_verification(case_id: str, db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)
    _verify_and_store(db, case, case_id)
    return get_case(case_id, db)


@router.post("/{case_id}/finance/approve", response_model=PaymentCaseResponse)
def approve_finance(case_id: str, req: DecisionRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    case = get_case_or_404(db, case_id)
    if not case.verification_results:
        raise HTTPException(status_code=400, detail="Finance approval blocked: verification has not been completed for this case.")

    verification_data = json.loads(case.verification_results)
    mismatched = verification_data.get("mismatched", 0)
    missing = verification_data.get("missing", 0)
    needs_review = verification_data.get("needs_review", 0)
    has_exceptions = mismatched > 0 or missing > 0 or needs_review > 0

    parts = []
    if mismatched:
        parts.append(f"{mismatched} mismatch{'es' if mismatched != 1 else ''}")
    if missing:
        parts.append(f"{missing} missing field{'s' if missing != 1 else ''}")
    if needs_review:
        parts.append(f"{needs_review} field{'s' if needs_review != 1 else ''} needing review")

    # Finance has full authority to approve regardless of mismatches,
    # missing fields, or needs-review flags - the case still moves to
    # Audit for the final decision either way.
    case.finance_status = "Approved"
    case.finance_remarks = req.remarks
    case.finance_decided_at = datetime.now(timezone.utc)
    case.finance_user = user.name
    case.status = "Finance Approved"
    case.updated_at = datetime.now(timezone.utc)

    action = "Finance Approved with Exceptions" if has_exceptions else "Finance Approved"
    remarks = f"{req.remarks} [Forwarded despite: {', '.join(parts)}]" if has_exceptions else req.remarks
    add_history(db, case_id, action=action, role="Finance", user_name=case.finance_user, remarks=remarks)
    db.commit()
    return get_case(case_id, db)


@router.post("/{case_id}/finance/reject", response_model=PaymentCaseResponse)
def reject_finance(case_id: str, req: DecisionRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    case = get_case_or_404(db, case_id)
    case.finance_status = "Rejected"
    case.finance_remarks = req.remarks
    case.finance_decided_at = datetime.now(timezone.utc)
    case.finance_user = user.name
    case.status = "Finance Rejected"
    case.updated_at = datetime.now(timezone.utc)

    add_history(db, case_id, action="Finance Rejected", role="Finance", user_name=case.finance_user, remarks=req.remarks)
    db.commit()
    return get_case(case_id, db)


@router.post("/{case_id}/audit/approve", response_model=PaymentCaseResponse)
def approve_audit(case_id: str, req: DecisionRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    case = get_case_or_404(db, case_id)
    if case.finance_status != "Approved":
        raise HTTPException(status_code=400, detail="Audit approval blocked: this case has not been approved by Finance yet.")

    case.audit_status = "Approved"
    case.audit_remarks = req.remarks
    case.audit_decided_at = datetime.now(timezone.utc)
    case.audit_user = user.name
    case.status = "Audit Approved"
    case.updated_at = datetime.now(timezone.utc)

    add_history(db, case_id, action="Audit Approved", role="Audit", user_name=case.audit_user, remarks=req.remarks)
    db.commit()
    _enforce_case_retention(db)
    return get_case(case_id, db)


@router.post("/{case_id}/audit/reject", response_model=PaymentCaseResponse)
def reject_audit(case_id: str, req: DecisionRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    case = get_case_or_404(db, case_id)
    if case.finance_status != "Approved":
        raise HTTPException(status_code=400, detail="Audit decision blocked: this case has not been approved by Finance yet.")

    case.audit_status = "Rejected"
    case.audit_remarks = req.remarks
    case.audit_decided_at = datetime.now(timezone.utc)
    case.audit_user = user.name
    case.status = "Audit Rejected"
    case.updated_at = datetime.now(timezone.utc)

    add_history(db, case_id, action="Audit Rejected", role="Audit", user_name=case.audit_user, remarks=req.remarks)
    db.commit()
    return get_case(case_id, db)


@router.get("/{case_id}/history", response_model=List[HistoryItemResponse])
def get_case_history(case_id: str, db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)
    return [
        HistoryItemResponse(id=h.id, case_id=h.case_id, timestamp=h.timestamp, action=h.action, role=h.role, user_name=h.user_name, remarks=h.remarks)
        for h in case.history
    ]


_DOWNLOAD_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".msg": "application/vnd.ms-outlook",
    ".eml": "message/rfc822",
    ".txt": "text/plain",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


@router.get("/{case_id}/documents/{doc_id}/download")
def download_document(case_id: str, doc_id: str, db: Session = Depends(get_db)):
    doc = db.query(CaseDocument).filter(CaseDocument.case_id == case_id, CaseDocument.id == doc_id).first()
    if not doc or not Path(doc.file_path).exists():
        raise HTTPException(status_code=404, detail="Document file not found on the server.")
    media_type = _DOWNLOAD_MEDIA_TYPES.get(Path(doc.file_name).suffix.lower(), "application/octet-stream")
    return FileResponse(path=doc.file_path, filename=doc.file_name, media_type=media_type)


@router.delete("/{case_id}")
def delete_case(case_id: str, db: Session = Depends(get_db)):
    case = get_case_or_404(db, case_id)
    case_dir = BASE_UPLOADS / case_id
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    db.delete(case)
    db.commit()
    return {"detail": f"Case '{case_id}' deleted."}
