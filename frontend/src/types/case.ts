// Mirrors backend/app/schemas/payment.py - the backend is the single
// source of truth for shape; this file just types its JSON responses.

export interface ExtractedFields {
  vendor_name: string | null;
  branch_location: string | null;
  invoice_number: string | null;
  invoice_amount: number | null;
  currency: string | null;
  invoice_date: string | null;
  due_date: string | null;
  exchange_rate: number | null;
  mawb_mbl: string | null;
  hawb_hbl: string | null;
  job_number: string | null;
  requires_ocr: boolean;
  ocr_low_confidence: boolean;
  document_type: string | null;
  source_document: string | null;
}

export type VerificationStatus = "MATCHED" | "MISMATCH" | "MISSING" | "N/A" | "NEEDS_REVIEW";

export type OracleSource = "pdf" | "text" | "image";

export interface EvidenceCandidate {
  value: string;
  source_document: string;
}

export interface VerificationItem {
  field: string;
  oracle_value: string | null;
  supporting_value: string | null;
  source_document: string | null;
  status: VerificationStatus;
  details: string;
  candidates: EvidenceCandidate[];
  conflicting_sources: boolean;
}

export interface BuyingRateComponent {
  label: string;
  amount: number;
  currency: string;
  per_unit: boolean;
}

export interface BuyingRateVerification {
  status: "MATCHED" | "MISMATCH" | "UNABLE_TO_VERIFY";
  agreed_source_document: string | null;
  agreed_components: BuyingRateComponent[];
  agreed_total: number | null;
  agreed_currency: string | null;
  charged_components: BuyingRateComponent[];
  charged_total: number | null;
  charged_currency: string | null;
  charged_source_document: string | null;
  difference: number | null;
  details: string;
}

export interface VerificationSummary {
  completed: boolean;
  total_applicable: number;
  matched: number;
  mismatched: number;
  missing: number;
  na_count: number;
  needs_review: number;
  score: number;
  overall_status: "PASSED" | "NEEDS_REVIEW";
  items: VerificationItem[];
  mismatches: string[];
  missing_items: string[];
  needs_review_items: string[];
  ocr_documents_used: string[];
  low_confidence_documents: string[];
  buying_rate_verification: BuyingRateVerification | null;
}

export type DecisionStatus = "Pending" | "Approved" | "Rejected";

export type CaseStatus =
  | "Draft"
  | "Verification Pending"
  | "Verified"
  | "Needs Review"
  | "Finance Approved"
  | "Finance Rejected"
  | "Audit Approved"
  | "Audit Rejected";

export interface DocumentRecord {
  id: string;
  case_id: string;
  file_name: string;
  file_type: "oracle" | "supporting";
  file_size: number;
  used_ocr: boolean;
  ocr_low_confidence: boolean;
  document_type: string | null;
  uploaded_at: string;
  extracted_data: ExtractedFields | null;
}

export interface HistoryItem {
  id: number;
  case_id: string;
  timestamp: string;
  action: string;
  role: string | null;
  user_name: string;
  remarks: string;
}

export interface PaymentCase {
  id: string;
  case_number: string;
  vendor_name: string | null;
  branch_location: string | null;
  request_number: string | null;
  invoice_number: string | null;
  invoice_amount: number | null;
  currency: string | null;
  invoice_date: string | null;
  due_date: string | null;
  exchange_rate: number | null;
  mawb_mbl: string | null;
  hawb_hbl: string | null;
  job_number: string | null;

  status: CaseStatus;
  ai_score: number;

  oracle_document_name: string | null;
  oracle_source: OracleSource | null;
  oracle_extracted_data: ExtractedFields | null;
  supporting_extracted_data: ExtractedFields[] | null;
  verification_results: VerificationSummary | null;

  finance_status: DecisionStatus;
  finance_remarks: string;
  finance_decided_at: string | null;
  finance_user: string | null;

  audit_status: DecisionStatus;
  audit_remarks: string;
  audit_decided_at: string | null;
  audit_user: string | null;

  created_at: string;
  updated_at: string;

  documents: DocumentRecord[];
  history: HistoryItem[];
}

export interface CaseListItem {
  id: string;
  case_number: string;
  vendor_name: string | null;
  request_number: string | null;
  invoice_number: string | null;
  invoice_amount: number | null;
  currency: string | null;
  status: CaseStatus;
  ai_score: number;
  finance_status: DecisionStatus;
  audit_status: DecisionStatus;
  created_at: string;
  updated_at: string;
  documents_count: number;
}

export interface DashboardMetrics {
  total_cases: number;
  pending_verification: number;
  pending_finance: number;
  pending_audit: number;
  verified_cases: number;
  rejected_cases: number;
  total_amount_verified: number;
}
