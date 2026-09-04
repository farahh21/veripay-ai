from datetime import datetime, timezone
import json
from sqlalchemy import Column, DateTime, Float, Integer, String, Text, ForeignKey
from sqlalchemy.orm import relationship

from app.database.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class PaymentCase(Base):
    __tablename__ = "payment_cases"

    id = Column(String, primary_key=True, index=True)  # e.g. "CASE-20260728-AB12"
    case_number = Column(String, unique=True, index=True, nullable=False)

    # Core Reference Fields from Oracle
    vendor_name = Column(String, nullable=True)
    branch_location = Column(String, nullable=True)
    # Oracle's own internal payment-request tracking number - distinct
    # from invoice_number (the vendor's own invoice reference). Indexed so
    # "search by request number and jump straight to the case" is a fast
    # exact lookup, not a table scan.
    request_number = Column(String, nullable=True, index=True)
    invoice_number = Column(String, nullable=True)
    invoice_amount = Column(Float, nullable=True)
    currency = Column(String, nullable=True)
    invoice_date = Column(String, nullable=True)
    due_date = Column(String, nullable=True)
    exchange_rate = Column(Float, nullable=True)
    mawb_mbl = Column(String, nullable=True)
    hawb_hbl = Column(String, nullable=True)
    job_number = Column(String, nullable=True)

    # Workflow Status
    # Statuses: "Draft", "Verification Pending", "Verified", "Needs Review", "Finance Approved", "Finance Rejected", "Audit Approved", "Audit Rejected"
    status = Column(String, default="Draft", nullable=False)
    ai_score = Column(Float, default=0.0, nullable=False)

    # Full JSON Payloads
    oracle_document_name = Column(String, nullable=True)
    oracle_document_path = Column(String, nullable=True)
    oracle_source = Column(String, nullable=True)  # "pdf" | "text" | "image"
    oracle_extracted_data = Column(Text, nullable=True)  # JSON string
    supporting_extracted_data = Column(Text, nullable=True)  # JSON string
    verification_results = Column(Text, nullable=True)  # JSON string

    # Finance Decision
    finance_status = Column(String, default="Pending", nullable=False)  # "Pending", "Approved", "Rejected"
    finance_remarks = Column(Text, default="", nullable=False)
    finance_decided_at = Column(DateTime, nullable=True)
    finance_user = Column(String, nullable=True)

    # Audit Decision
    audit_status = Column(String, default="Pending", nullable=False)  # "Pending", "Approved", "Rejected"
    audit_remarks = Column(Text, default="", nullable=False)
    audit_decided_at = Column(DateTime, nullable=True)
    audit_user = Column(String, nullable=True)

    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    # Relationships
    documents = relationship("CaseDocument", back_populates="case", cascade="all, delete-orphan")
    history = relationship("CaseHistory", back_populates="case", cascade="all, delete-orphan", order_by="CaseHistory.timestamp.asc()")


class CaseDocument(Base):
    __tablename__ = "case_documents"

    id = Column(String, primary_key=True, index=True)  # e.g. "DOC-..."
    case_id = Column(String, ForeignKey("payment_cases.id"), nullable=False, index=True)

    file_name = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    file_type = Column(String, nullable=False)  # "oracle" or "supporting"
    file_size = Column(Integer, default=0, nullable=False)

    used_ocr = Column(Integer, default=0, nullable=False)  # 0 or 1
    ocr_low_confidence = Column(Integer, default=0, nullable=False)  # 0 or 1
    document_type = Column(String, nullable=True)
    extracted_data = Column(Text, nullable=True)  # JSON string of ExtractedFields
    raw_text = Column(Text, nullable=True)

    uploaded_at = Column(DateTime, default=utcnow, nullable=False)

    case = relationship("PaymentCase", back_populates="documents")


class CaseHistory(Base):
    __tablename__ = "case_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    case_id = Column(String, ForeignKey("payment_cases.id"), nullable=False, index=True)

    timestamp = Column(DateTime, default=utcnow, nullable=False)
    action = Column(String, nullable=False)  # e.g. "Case Created", "Oracle Uploaded", "Verified", "Finance Approved"
    role = Column(String, nullable=True)  # "System", "Finance", "Audit", "User"
    user_name = Column(String, default="User", nullable=False)
    remarks = Column(Text, default="", nullable=False)

    case = relationship("PaymentCase", back_populates="history")