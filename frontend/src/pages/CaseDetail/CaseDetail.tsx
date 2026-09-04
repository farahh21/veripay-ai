import { useCallback, useEffect, useState } from "react";
import { useParams, Link as RouterLink } from "react-router-dom";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import Typography from "@mui/material/Typography";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Alert from "@mui/material/Alert";
import Divider from "@mui/material/Divider";
import Chip from "@mui/material/Chip";
import Link from "@mui/material/Link";
import Grid from "@mui/material/Grid";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import DownloadIcon from "@mui/icons-material/DownloadOutlined";
import InsertDriveFileIcon from "@mui/icons-material/InsertDriveFileOutlined";
import WarningAmberIcon from "@mui/icons-material/WarningAmberOutlined";

import {
  getCase,
  uploadOracleDocument,
  uploadSupportingDocuments,
  runVerification,
  approveFinance,
  rejectFinance,
  approveAudit,
  rejectAudit,
  documentDownloadUrl,
  ApiError,
} from "../../services/api";
import type { PaymentCase } from "../../types/case";
import { LoadingState, ErrorState } from "../../components/AsyncState/AsyncState";
import StatusChip from "../../components/StatusChip/StatusChip";
import UploadBox from "../../components/UploadBox/UploadBox";
import { formatAmount, formatDateTime, formatFileSize, display } from "../../utils/format";

const FIELD_ORDER = [
  "Vendor Name", "Branch Location", "Invoice Number", "Invoice Amount", "Currency",
  "Invoice Date", "Due Date", "Exchange Rate", "MAWB / MBL", "HAWB / HBL", "Job Number",
];

function SummaryStat({ label, value, color }: { label: string; value: number; color: string }) {
  return (
    <Box sx={{ textAlign: "center", minWidth: 84 }}>
      <Typography variant="h2" sx={{ color: color === "text" ? "text.primary" : `${color}.main`, fontSize: "1.7rem" }}>
        {value}
      </Typography>
      <Typography variant="caption" color="text.secondary">
        {label}
      </Typography>
    </Box>
  );
}

function CaseDetail() {
  const { caseId } = useParams<{ caseId: string }>();
  // Keying by caseId below forces a full remount whenever the user
  // navigates from one case to another, so this component's state never
  // needs to be manually reset for a new id - it's just freshly initialized.
  return caseId ? <CaseDetailView key={caseId} caseId={caseId} /> : null;
}

function CaseDetailView({ caseId }: { caseId: string }) {
  const [caseData, setCaseData] = useState<PaymentCase | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");

  const reload = useCallback(() => {
    return getCase(caseId)
      .then(setCaseData)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Failed to load this case."));
  }, [caseId]);

  useEffect(() => {
    reload().finally(() => setLoading(false));
  }, [reload]);

  const runAction = async (action: () => Promise<PaymentCase>) => {
    setActionError("");
    setBusy(true);
    try {
      const updated = await action();
      setCaseData(updated);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <LoadingState label="Loading case..." />;
  if (error) return <ErrorState message={error} />;
  if (!caseData) return null;

  const vr = caseData.verification_results;
  const oracleDoc = caseData.documents.find((d) => d.file_type === "oracle");
  const supportingDocs = caseData.documents.filter((d) => d.file_type === "supporting");
  const canRunVerification = Boolean(oracleDoc) && supportingDocs.length > 0 && !vr;

  return (
    <Box sx={{ maxWidth: 1080 }}>
      <Link component={RouterLink} to="/payment-cases" sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, mb: 2, fontSize: "0.85rem" }}>
        <ArrowBackIcon fontSize="small" /> All Payment Cases
      </Link>

      <Card sx={{ p: 3, mb: 3 }}>
        <Stack direction={{ xs: "column", md: "row" }} sx={{ justifyContent: "space-between", gap: 2 }}>
          <Box>
            <Typography variant="caption" color="text.secondary">
              CASE
            </Typography>
            <Typography variant="h1" sx={{ fontFamily: "monospace", fontSize: "1.5rem" }}>
              {caseData.case_number}
            </Typography>
            <Stack direction="row" sx={{ mt: 1, gap: 1, flexWrap: "wrap" }}>
              <StatusChip status={caseData.status} kind="case" />
              <Chip size="small" variant="outlined" label={`Finance: ${caseData.finance_status}`} />
              <Chip size="small" variant="outlined" label={`Audit: ${caseData.audit_status}`} />
            </Stack>
          </Box>
          <Grid container spacing={1} sx={{ maxWidth: 420 }}>
            <Grid size={6}>
              <Typography variant="caption" color="text.secondary">Vendor</Typography>
              <Typography variant="body2" sx={{ fontWeight: 700 }}>{display(caseData.vendor_name)}</Typography>
            </Grid>
            <Grid size={6}>
              <Typography variant="caption" color="text.secondary">Request No.</Typography>
              <Typography variant="body2" sx={{ fontWeight: 700 }}>{display(caseData.request_number)}</Typography>
            </Grid>
            <Grid size={6}>
              <Typography variant="caption" color="text.secondary">Invoice Number</Typography>
              <Typography variant="body2" sx={{ fontWeight: 700 }}>{display(caseData.invoice_number)}</Typography>
            </Grid>
            <Grid size={6}>
              <Typography variant="caption" color="text.secondary">Amount</Typography>
              <Typography variant="body2" sx={{ fontWeight: 700 }}>{formatAmount(caseData.invoice_amount, caseData.currency)}</Typography>
            </Grid>
            <Grid size={6}>
              <Typography variant="caption" color="text.secondary">AI Score</Typography>
              <Typography variant="body2" sx={{ fontWeight: 700 }}>{vr ? `${caseData.ai_score}%` : "Not verified yet"}</Typography>
            </Grid>
          </Grid>
        </Stack>
      </Card>

      {/* Documents */}
      <Card sx={{ p: 3, mb: 3 }}>
        <Typography variant="h3" sx={{ mb: 2 }}>Documents</Typography>

        <Stack direction="row" sx={{ alignItems: "center", gap: 1, mb: 1 }}>
          <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>Oracle Payment Document</Typography>
          {caseData.oracle_source && (
            <Chip
              size="small"
              variant="outlined"
              label={caseData.oracle_source === "pdf" ? "Source: PDF upload" : caseData.oracle_source === "text" ? "Source: Pasted text" : "Source: Screenshot (OCR)"}
            />
          )}
        </Stack>
        {oracleDoc ? (
          <DocumentRow caseId={caseData.id} doc={oracleDoc} />
        ) : (
          <UploadBox
            label="Upload Oracle document"
            hint="Upload exactly as exported from Oracle"
            onFiles={(files) => runAction(() => uploadOracleDocument(caseData.id, files[0])).then(reload)}
          />
        )}

        <Divider sx={{ my: 2.5 }} />

        <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1 }}>Supporting Documents ({supportingDocs.length})</Typography>
        <Stack spacing={1} sx={{ mb: 2 }}>
          {supportingDocs.map((doc) => (
            <DocumentRow key={doc.id} caseId={caseData.id} doc={doc} />
          ))}
        </Stack>
        <UploadBox
          label="Add supporting document(s)"
          hint="PDFs, or a .msg/.eml rate correspondence - adding or replacing evidence resets verification and any prior approvals"
          kind="pdf-and-email"
          multiple
          onFiles={(files) => runAction(() => uploadSupportingDocuments(caseData.id, files)).then(reload)}
        />

        {canRunVerification && (
          <Button sx={{ mt: 2 }} variant="contained" disabled={busy} onClick={() => runAction(() => runVerification(caseData.id)).then(reload)}>
            Run AI Verification
          </Button>
        )}
        {actionError && <Alert severity="error" sx={{ mt: 2 }}>{actionError}</Alert>}
      </Card>

      {/* Verification results */}
      {vr && (
        <Card sx={{ p: 3, mb: 3 }}>
          <Stack direction="row" sx={{ mb: 2, justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 2 }}>
            <Typography variant="h3">Verification Results</Typography>
            <Stack direction="row" spacing={3}>
              <SummaryStat label="Matched" value={vr.matched} color="success" />
              <SummaryStat label="Mismatch" value={vr.mismatched} color="error" />
              <SummaryStat label="Missing" value={vr.missing} color="warning" />
              <SummaryStat label="Needs Review" value={vr.needs_review} color="secondary" />
              <SummaryStat label="N/A" value={vr.na_count} color="text" />
              <Box sx={{ textAlign: "center", minWidth: 84 }}>
                <Typography variant="h2" sx={{ fontSize: "1.7rem" }}>{vr.score}%</Typography>
                <Typography variant="caption" color="text.secondary">Score</Typography>
              </Box>
            </Stack>
          </Stack>

          {vr.ocr_documents_used.length > 0 && (
            <Alert severity="info" icon={<WarningAmberIcon fontSize="small" />} sx={{ mb: 2 }}>
              OCR was used to read: {vr.ocr_documents_used.join(", ")}.
              {vr.low_confidence_documents.length > 0 && ` Low OCR confidence on: ${vr.low_confidence_documents.join(", ")} - please double-check these values manually.`}
            </Alert>
          )}

          <TableContainer sx={{ overflowX: "auto" }}>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Field</TableCell>
                  <TableCell>Oracle</TableCell>
                  <TableCell>Supporting Evidence</TableCell>
                  <TableCell>Source</TableCell>
                  <TableCell>Result</TableCell>
                  <TableCell>Details</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {[...vr.items]
                  .sort((a, b) => FIELD_ORDER.indexOf(a.field) - FIELD_ORDER.indexOf(b.field))
                  .map((item) => (
                    <TableRow key={item.field} hover>
                      <TableCell sx={{ fontWeight: 700 }}>{item.field}</TableCell>
                      <TableCell>{display(item.oracle_value)}</TableCell>
                      <TableCell>{display(item.supporting_value)}</TableCell>
                      <TableCell sx={{ fontSize: "0.78rem", color: "text.secondary" }}>{item.source_document ?? "-"}</TableCell>
                      <TableCell>
                        <StatusChip status={item.status} kind="verification" />
                        {item.conflicting_sources && (
                          <Chip size="small" label="Conflicting sources" color="warning" variant="outlined" sx={{ ml: 0.5 }} />
                        )}
                      </TableCell>
                      <TableCell sx={{ fontSize: "0.8rem", color: "text.secondary", maxWidth: 280 }}>{item.details}</TableCell>
                    </TableRow>
                  ))}
              </TableBody>
            </Table>
          </TableContainer>

          {vr.buying_rate_verification && (
            <Box sx={{ mt: 3 }}>
              <Divider sx={{ mb: 2 }} />
              <Stack direction="row" sx={{ mb: 1.5, justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 1 }}>
                <Typography variant="h4">Buying Rate Verification</Typography>
                <StatusChip status={vr.buying_rate_verification.status} kind="verification" />
              </Stack>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                {vr.buying_rate_verification.details}
              </Typography>
              <Grid container spacing={2}>
                <Grid size={{ xs: 12, sm: 6 }}>
                  <Typography variant="overline" color="primary.main" sx={{ display: "block", lineHeight: 1.4 }}>
                    From Email Conversation
                  </Typography>
                  <Typography variant="subtitle2" sx={{ mb: 0.5 }}>
                    Final Agreed Rate
                    {vr.buying_rate_verification.agreed_total != null && (
                      <Typography component="span" sx={{ fontWeight: 700, ml: 1 }}>
                        {vr.buying_rate_verification.agreed_currency} {vr.buying_rate_verification.agreed_total.toFixed(2)}
                      </Typography>
                    )}
                  </Typography>
                  {vr.buying_rate_verification.agreed_source_document && (
                    <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 0.5 }}>
                      Source: {vr.buying_rate_verification.agreed_source_document}
                    </Typography>
                  )}
                  {vr.buying_rate_verification.agreed_components.length > 0 ? (
                    <Stack spacing={0.5}>
                      {vr.buying_rate_verification.agreed_components.map((c, i) => (
                        <Stack key={i} direction="row" sx={{ justifyContent: "space-between", fontSize: "0.85rem" }}>
                          <Typography variant="body2" color="text.secondary">
                            {c.label}
                            {c.per_unit && (
                              <Typography component="span" variant="caption" color="warning.main" sx={{ ml: 0.5 }}>
                                (per unit - not in total)
                              </Typography>
                            )}
                          </Typography>
                          <Typography variant="body2">{c.currency} {c.amount.toFixed(2)}{c.per_unit ? "/unit" : ""}</Typography>
                        </Stack>
                      ))}
                    </Stack>
                  ) : (
                    <Typography variant="body2" color="text.secondary">No rate identified from the correspondence.</Typography>
                  )}
                </Grid>
                <Grid size={{ xs: 12, sm: 6 }}>
                  <Typography variant="overline" color="secondary.main" sx={{ display: "block", lineHeight: 1.4 }}>
                    From Invoice / Debit Note Document
                  </Typography>
                  <Typography variant="subtitle2" sx={{ mb: 0.5 }}>
                    Charged in Documents
                    {vr.buying_rate_verification.charged_total != null && (
                      <Typography component="span" sx={{ fontWeight: 700, ml: 1 }}>
                        {vr.buying_rate_verification.charged_currency} {vr.buying_rate_verification.charged_total.toFixed(2)}
                      </Typography>
                    )}
                  </Typography>
                  {vr.buying_rate_verification.charged_components.length > 0 ? (
                    <Stack spacing={0.5}>
                      {vr.buying_rate_verification.charged_components.map((c, i) => (
                        <Stack key={i} direction="row" sx={{ justifyContent: "space-between", fontSize: "0.85rem" }}>
                          <Typography variant="body2" color="text.secondary">{c.label}</Typography>
                          <Typography variant="body2">{c.currency} {c.amount.toFixed(2)}</Typography>
                        </Stack>
                      ))}
                    </Stack>
                  ) : (
                    <Typography variant="body2" color="text.secondary">No charges could be read from a supporting document.</Typography>
                  )}
                  {vr.buying_rate_verification.charged_source_document && (
                    <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.5 }}>
                      Source: {vr.buying_rate_verification.charged_source_document}
                    </Typography>
                  )}
                </Grid>
              </Grid>
              {vr.buying_rate_verification.difference != null && vr.buying_rate_verification.difference !== 0 && (
                <Alert severity={vr.buying_rate_verification.status === "MISMATCH" ? "error" : "warning"} sx={{ mt: 2 }}>
                  Difference: {vr.buying_rate_verification.difference > 0 ? "+" : ""}{vr.buying_rate_verification.difference.toFixed(2)} {vr.buying_rate_verification.charged_currency}
                </Alert>
              )}
            </Box>
          )}
        </Card>
      )}

      {/* Finance approval */}
      <Card sx={{ p: 3, mb: 3 }}>
        <Typography variant="h3" sx={{ mb: 2 }}>Finance Approval</Typography>
        {caseData.finance_status === "Pending" ? (
          <Stack spacing={2}>
            {!vr && <Alert severity="warning">Finance approval is blocked until AI verification has been completed.</Alert>}
            <Stack direction="row" spacing={2} sx={{ justifyContent: "center" }}>
              <Button
                variant="contained"
                color="success"
                disabled={!vr || busy}
                onClick={() => runAction(() => approveFinance(caseData.id, ""))}
              >
                Approve
              </Button>
              <Button
                variant="outlined"
                color="error"
                disabled={!vr || busy}
                onClick={() => runAction(() => rejectFinance(caseData.id, ""))}
              >
                Reject
              </Button>
            </Stack>
          </Stack>
        ) : (
          <DecisionSummary status={caseData.finance_status} remarks={caseData.finance_remarks} user={caseData.finance_user} decidedAt={caseData.finance_decided_at} />
        )}
      </Card>

      {/* Audit approval */}
      <Card sx={{ p: 3, mb: 3 }}>
        <Typography variant="h3" sx={{ mb: 2 }}>Audit Approval</Typography>
        {caseData.audit_status === "Pending" ? (
          <Stack spacing={2}>
            {caseData.finance_status !== "Approved" && (
              <Alert severity="warning">Audit approval is blocked until this case has been approved by Finance.</Alert>
            )}
            <Stack direction="row" spacing={2} sx={{ justifyContent: "center" }}>
              <Button
                variant="contained"
                color="success"
                disabled={caseData.finance_status !== "Approved" || busy}
                onClick={() => runAction(() => approveAudit(caseData.id, ""))}
              >
                Approve
              </Button>
              <Button
                variant="outlined"
                color="error"
                disabled={caseData.finance_status !== "Approved" || busy}
                onClick={() => runAction(() => rejectAudit(caseData.id, ""))}
              >
                Reject
              </Button>
            </Stack>
          </Stack>
        ) : (
          <DecisionSummary status={caseData.audit_status} remarks={caseData.audit_remarks} user={caseData.audit_user} decidedAt={caseData.audit_decided_at} />
        )}
      </Card>

      {/* History */}
      <Card sx={{ p: 3, mb: 5 }}>
        <Typography variant="h3" sx={{ mb: 2 }}>Case History</Typography>
        <Stack spacing={1.5}>
          {caseData.history.map((h) => (
            <Box key={h.id} sx={{ display: "flex", gap: 2, alignItems: "flex-start" }}>
              <Typography variant="caption" color="text.secondary" sx={{ minWidth: 150 }}>
                {formatDateTime(h.timestamp)}
              </Typography>
              <Box sx={{ flex: 1 }}>
                <Typography variant="body2" sx={{ fontWeight: 700 }}>
                  {h.action} {h.role && <Chip size="small" label={h.role} sx={{ ml: 1 }} />}
                </Typography>
                {h.remarks && <Typography variant="body2" color="text.secondary">{h.remarks}</Typography>}
              </Box>
            </Box>
          ))}
        </Stack>
      </Card>
    </Box>
  );
}

function DocumentRow({ caseId, doc }: { caseId: string; doc: PaymentCase["documents"][number] }) {
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, p: 1.5, border: "1px solid", borderColor: "divider", borderRadius: 2 }}>
      <InsertDriveFileIcon color="action" />
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography variant="body2" sx={{ fontWeight: 700, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {doc.file_name}
        </Typography>
        <Stack direction="row" spacing={1} sx={{ mt: 0.25, flexWrap: "wrap" }}>
          <Typography variant="caption" color="text.secondary">{formatFileSize(doc.file_size)}</Typography>
          {doc.document_type && doc.document_type !== "unknown" && (
            <Chip size="small" variant="outlined" label={doc.document_type.replace(/_/g, " ")} />
          )}
          {doc.used_ocr && <Chip size="small" color="info" variant="outlined" label={doc.ocr_low_confidence ? "OCR (low confidence)" : "OCR used"} />}
        </Stack>
      </Box>
      <Button size="small" startIcon={<DownloadIcon />} href={documentDownloadUrl(caseId, doc.id)} target="_blank" rel="noreferrer">
        Download
      </Button>
    </Box>
  );
}

function DecisionSummary({ status, remarks, user, decidedAt }: { status: string; remarks: string; user: string | null; decidedAt: string | null }) {
  return (
    <Box>
      <StatusChip status={status} kind="decision" />
      {remarks && <Typography variant="body2" sx={{ mt: 1.5 }}>{remarks}</Typography>}
      <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1.5 }}>
        {user} - {formatDateTime(decidedAt)}
      </Typography>
    </Box>
  );
}

export default CaseDetail;
