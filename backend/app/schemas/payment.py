from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class ExtractedFields(BaseModel):
    vendor_name: Optional[str] = None
    branch_location: Optional[str] = None
    # Oracle's own "Request No." - a separate identifier from invoice_number
    # (Oracle's internal payment-request tracking number, not the vendor's
    # invoice reference). The SAME number that appears in the Oracle
    # notification email's own subject line/filename ("Action Required
    # 202609008 Your Approval is Required...").
    request_number: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_amount: Optional[float] = None
    currency: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    exchange_rate: Optional[float] = None
    mawb_mbl: Optional[str] = None
    hawb_hbl: Optional[str] = None
    job_number: Optional[str] = None
    requires_ocr: bool = False
    ocr_low_confidence: bool = False
    document_type: Optional[str] = None
    source_document: Optional[str] = None
    # The document's full extracted text - kept alongside the structured
    # fields so verification can fall back to "does Oracle's own ID value
    # appear literally anywhere in this document" when no label-based
    # extraction path found it. Real documents keep inventing new label
    # wordings (MAWB No / M-B/L No / bare AWB / Sea Waybill No / ...) -
    # rather than chase each one individually, the value itself is the
    # more reliable, general signal once we know what to look for.
    raw_text: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class EvidenceCandidate(BaseModel):
    value: str
    source_document: str


class VerificationItem(BaseModel):
    field: str
    oracle_value: Optional[str] = None
    supporting_value: Optional[str] = None
    source_document: Optional[str] = None
    status: str  # "MATCHED", "MISMATCH", "MISSING", "N/A", "NEEDS_REVIEW"
    details: str
    candidates: List[EvidenceCandidate] = []
    conflicting_sources: bool = False


class BuyingRateComponent(BaseModel):
    label: str
    amount: float
    currency: str
    # True when `amount` is a PER-UNIT rate ("USD 3.23/Kg"), not a flat
    # charge - real, needed to avoid quietly summing a rate as if it were
    # a total (a genuine "$3.23" line would badly understate the real
    # total, since the actual charge equals rate x weight, which the
    # correspondence rarely states outright). Never included when
    # computing agreed_total/charged_total; shown for transparency only,
    # UNLESS it can be safely resolved to a flat amount - see unit/qty/
    # ex_rate below.
    per_unit: bool = False
    # Present only on a per_unit component extracted from a document that
    # spelled out its own calculation (rate / unit X qty EX RATE fx =
    # total) - lets verification either cross-check this rate against
    # what was actually agreed (safest: no weight assumption needed), or,
    # failing that, independently compute rate x qty as a last resort.
    unit: Optional[str] = None
    qty: Optional[float] = None
    ex_rate: Optional[float] = None


class BuyingRateVerification(BaseModel):
    status: str  # "MATCHED", "MISMATCH", "UNABLE_TO_VERIFY"
    agreed_source_document: Optional[str] = None  # the email/correspondence thread this was read from
    agreed_components: List[BuyingRateComponent] = []
    agreed_total: Optional[float] = None
    agreed_currency: Optional[str] = None
    charged_components: List[BuyingRateComponent] = []
    charged_total: Optional[float] = None
    charged_currency: Optional[str] = None
    charged_source_document: Optional[str] = None
    difference: Optional[float] = None
    details: str = ""


class VerificationSummary(BaseModel):
    completed: bool = True
    total_applicable: int = 0
    matched: int = 0
    mismatched: int = 0
    missing: int = 0
    na_count: int = 0
    needs_review: int = 0
    score: float = 0.0
    overall_status: str  # "PASSED", "NEEDS_REVIEW"
    items: List[VerificationItem] = []
    mismatches: List[str] = []
    missing_items: List[str] = []
    needs_review_items: List[str] = []
    ocr_documents_used: List[str] = []
    low_confidence_documents: List[str] = []
    buying_rate_verification: Optional[BuyingRateVerification] = None


class DecisionRequest(BaseModel):
    remarks: str


class CaseCreateRequest(BaseModel):
    notes: Optional[str] = None


class OracleTextRequest(BaseModel):
    text: str


class DocumentResponse(BaseModel):
    id: str
    case_id: str
    file_name: str
    file_type: str
    file_size: int
    used_ocr: bool
    ocr_low_confidence: bool = False
    document_type: Optional[str] = None
    uploaded_at: datetime
    extracted_data: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class HistoryItemResponse(BaseModel):
    id: int
    case_id: str
    timestamp: datetime
    action: str
    role: Optional[str] = None
    user_name: str
    remarks: str

    model_config = ConfigDict(from_attributes=True)


class PaymentCaseResponse(BaseModel):
    id: str
    case_number: str
    vendor_name: Optional[str] = None
    branch_location: Optional[str] = None
    request_number: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_amount: Optional[float] = None
    currency: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    exchange_rate: Optional[float] = None
    mawb_mbl: Optional[str] = None
    hawb_hbl: Optional[str] = None
    job_number: Optional[str] = None

    status: str
    ai_score: float

    oracle_document_name: Optional[str] = None
    oracle_source: Optional[str] = None
    oracle_extracted_data: Optional[Dict[str, Any]] = None
    supporting_extracted_data: Optional[List[Dict[str, Any]]] = None
    verification_results: Optional[VerificationSummary] = None

    finance_status: str
    finance_remarks: str
    finance_decided_at: Optional[datetime] = None
    finance_user: Optional[str] = None

    audit_status: str
    audit_remarks: str
    audit_decided_at: Optional[datetime] = None
    audit_user: Optional[str] = None

    created_at: datetime
    updated_at: datetime

    documents: List[DocumentResponse] = []
    history: List[HistoryItemResponse] = []

    model_config = ConfigDict(from_attributes=True)


class CaseListItemResponse(BaseModel):
    id: str
    case_number: str
    vendor_name: Optional[str] = None
    request_number: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_amount: Optional[float] = None
    currency: Optional[str] = None
    status: str
    ai_score: float
    finance_status: str
    audit_status: str
    created_at: datetime
    updated_at: datetime
    documents_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class DashboardMetrics(BaseModel):
    total_cases: int
    pending_verification: int
    pending_finance: int
    pending_audit: int
    verified_cases: int
    rejected_cases: int
    total_amount_verified: float