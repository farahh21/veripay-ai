import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import Card from "@mui/material/Card";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";

import { getCases, ApiError } from "../../services/api";
import type { CaseListItem } from "../../types/case";
import { LoadingState, ErrorState, EmptyState } from "../../components/AsyncState/AsyncState";
import StatusChip from "../../components/StatusChip/StatusChip";
import { formatAmount, formatDateTime } from "../../utils/format";

function Reports() {
  const navigate = useNavigate();
  const [cases, setCases] = useState<CaseListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    getCases()
      .then(setCases)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Failed to load reports."))
      .finally(() => setLoading(false));
  }, []);

  const summary = useMemo(() => {
    const auditApproved = cases.filter((c) => c.audit_status === "Approved");
    const rejected = cases.filter((c) => c.finance_status === "Rejected" || c.audit_status === "Rejected");
    const avgScore = cases.length ? Math.round(cases.reduce((sum, c) => sum + (c.ai_score || 0), 0) / cases.length) : 0;
    const totalApprovedAmount = auditApproved.reduce((sum, c) => sum + (c.invoice_amount || 0), 0);
    return { auditApproved, rejected, avgScore, totalApprovedAmount };
  }, [cases]);

  return (
    <Box>
      <Typography variant="h1">Reports</Typography>
      <Typography variant="subtitle1" sx={{ mb: 3 }}>Portfolio-wide verification and approval summary across every case.</Typography>

      {loading && <LoadingState label="Loading reports..." />}
      {error && <ErrorState message={error} />}

      {!loading && !error && (
        <>
          <Box sx={{ display: "flex", gap: 2, mb: 3, flexWrap: "wrap" }}>
            <Card sx={{ p: 2.5, flex: 1, minWidth: 200 }}>
              <Typography variant="h2" sx={{ fontSize: "1.6rem" }}>{cases.length}</Typography>
              <Typography variant="body2" color="text.secondary">Total Cases</Typography>
            </Card>
            <Card sx={{ p: 2.5, flex: 1, minWidth: 200 }}>
              <Typography variant="h2" sx={{ fontSize: "1.6rem", color: "success.main" }}>{summary.auditApproved.length}</Typography>
              <Typography variant="body2" color="text.secondary">Fully Approved (Audit)</Typography>
            </Card>
            <Card sx={{ p: 2.5, flex: 1, minWidth: 200 }}>
              <Typography variant="h2" sx={{ fontSize: "1.6rem", color: "error.main" }}>{summary.rejected.length}</Typography>
              <Typography variant="body2" color="text.secondary">Rejected</Typography>
            </Card>
            <Card sx={{ p: 2.5, flex: 1, minWidth: 200 }}>
              <Typography variant="h2" sx={{ fontSize: "1.6rem" }}>{summary.avgScore}%</Typography>
              <Typography variant="body2" color="text.secondary">Average AI Score</Typography>
            </Card>
            <Card sx={{ p: 2.5, flex: 1, minWidth: 200 }}>
              <Typography variant="h2" sx={{ fontSize: "1.6rem" }}>{formatAmount(summary.totalApprovedAmount)}</Typography>
              <Typography variant="body2" color="text.secondary">Total Fully-Approved Value</Typography>
            </Card>
          </Box>

          <Card sx={{ p: 0 }}>
            <Typography variant="h3" sx={{ p: 2.5, pb: 1.5 }}>All Cases</Typography>
            {cases.length === 0 ? (
              <EmptyState title="No cases yet" description="Reports will populate once verification cases are created." />
            ) : (
              <TableContainer sx={{ overflowX: "auto" }}>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Case</TableCell>
                      <TableCell>Vendor</TableCell>
                      <TableCell>Amount</TableCell>
                      <TableCell>Score</TableCell>
                      <TableCell>Verification</TableCell>
                      <TableCell>Finance</TableCell>
                      <TableCell>Audit</TableCell>
                      <TableCell>Created</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {cases.map((c) => (
                      <TableRow key={c.id} hover sx={{ cursor: "pointer" }} onClick={() => navigate(`/cases/${c.id}`)}>
                        <TableCell sx={{ fontFamily: "monospace", fontWeight: 700, fontSize: "0.8rem" }}>{c.case_number}</TableCell>
                        <TableCell>{c.vendor_name ?? "-"}</TableCell>
                        <TableCell>{formatAmount(c.invoice_amount, c.currency)}</TableCell>
                        <TableCell>{c.ai_score ? `${c.ai_score}%` : "-"}</TableCell>
                        <TableCell><StatusChip status={c.status} kind="case" /></TableCell>
                        <TableCell><StatusChip status={c.finance_status} kind="decision" /></TableCell>
                        <TableCell><StatusChip status={c.audit_status} kind="decision" /></TableCell>
                        <TableCell>{formatDateTime(c.created_at)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            )}
          </Card>
        </>
      )}
    </Box>
  );
}

export default Reports;
