import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import Typography from "@mui/material/Typography";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Paper from "@mui/material/Paper";
import Button from "@mui/material/Button";
import PendingActionsIcon from "@mui/icons-material/PendingActionsOutlined";
import VerifiedIcon from "@mui/icons-material/VerifiedOutlined";
import RuleFolderIcon from "@mui/icons-material/RuleFolderOutlined";
import GavelIcon from "@mui/icons-material/GavelOutlined";

import { getCases, getMetrics, ApiError } from "../../services/api";
import type { CaseListItem, DashboardMetrics } from "../../types/case";
import { LoadingState, ErrorState } from "../../components/AsyncState/AsyncState";
import StatusChip from "../../components/StatusChip/StatusChip";
import { formatAmount, formatDateTime } from "../../utils/format";

function MetricCard({ label, value, icon, color }: { label: string; value: number | string; icon: React.ReactElement; color: string }) {
  return (
    <Card
      sx={{
        flex: 1,
        minWidth: 200,
        p: 2.5,
        display: "flex",
        alignItems: "center",
        gap: 2,
        "&:hover": { boxShadow: "0 6px 20px rgba(16,24,40,0.08)", transform: "translateY(-2px)" },
      }}
    >
      <Box
        sx={{
          width: 46,
          height: 46,
          borderRadius: 2.5,
          flexShrink: 0,
          bgcolor: `${color}.light`,
          color: `${color}.main`,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        {icon}
      </Box>
      <Box sx={{ minWidth: 0 }}>
        <Typography variant="h2" sx={{ fontSize: "1.6rem" }}>
          {value}
        </Typography>
        <Typography variant="body2" color="text.secondary" noWrap>
          {label}
        </Typography>
      </Box>
    </Card>
  );
}

function Dashboard() {
  const navigate = useNavigate();
  const [metrics, setMetrics] = useState<DashboardMetrics | null>(null);
  const [cases, setCases] = useState<CaseListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([getMetrics(), getCases()])
      .then(([m, c]) => {
        setMetrics(m);
        setCases(c.slice(0, 6));
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "Failed to load dashboard data."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <Box>
      <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", mb: 3 }}>
        <Box>
          <Typography variant="h1">Dashboard</Typography>
          <Typography variant="subtitle1">Welcome back - here is the current state of accounts payable verification.</Typography>
        </Box>
        <Button variant="contained" onClick={() => navigate("/new-verification")}>
          New Verification
        </Button>
      </Box>

      {loading && <LoadingState label="Loading dashboard..." />}
      {error && <ErrorState message={error} />}

      {!loading && !error && metrics && (
        <>
          <Box sx={{ display: "flex", gap: 2, mb: 3, flexWrap: "wrap" }}>
            <MetricCard label="Total Payment Cases" value={metrics.total_cases} icon={<RuleFolderIcon />} color="primary" />
            <MetricCard label="Pending Verification" value={metrics.pending_verification} icon={<PendingActionsIcon />} color="info" />
            <MetricCard label="Pending Finance Approval" value={metrics.pending_finance} icon={<VerifiedIcon />} color="warning" />
            <MetricCard label="Pending Audit Approval" value={metrics.pending_audit} icon={<GavelIcon />} color="secondary" />
          </Box>

          <Box sx={{ display: "flex", gap: 2, mb: 3, flexWrap: "wrap" }}>
            <MetricCard label="Verified / Approved Cases" value={metrics.verified_cases} icon={<VerifiedIcon />} color="success" />
            <MetricCard label="Rejected Cases" value={metrics.rejected_cases} icon={<GavelIcon />} color="error" />
            <MetricCard label="Total Amount Verified" value={formatAmount(metrics.total_amount_verified)} icon={<RuleFolderIcon />} color="primary" />
          </Box>

          <Card sx={{ p: 0 }}>
            <Box sx={{ p: 2.5, pb: 1.5, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <Typography variant="h3">Recent Cases</Typography>
              <Button size="small" onClick={() => navigate("/payment-cases")}>
                View all
              </Button>
            </Box>
            {cases.length === 0 ? (
              <Box sx={{ p: 4, textAlign: "center", color: "text.secondary" }}>No payment cases yet. Start a new verification to create one.</Box>
            ) : (
              <TableContainer component={Paper} elevation={0} sx={{ overflowX: "auto" }}>
                <Table size="small">
                  <TableHead>
                    <TableRow>
                      <TableCell>Case</TableCell>
                      <TableCell>Vendor</TableCell>
                      <TableCell>Amount</TableCell>
                      <TableCell>Status</TableCell>
                      <TableCell>Finance</TableCell>
                      <TableCell>Audit</TableCell>
                      <TableCell>Updated</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {cases.map((c) => (
                      <TableRow key={c.id} hover>
                        <TableCell>
                          <CardActionArea onClick={() => navigate(`/cases/${c.id}`)} sx={{ p: 0.5, borderRadius: 1, fontWeight: 700 }}>
                            {c.case_number}
                          </CardActionArea>
                        </TableCell>
                        <TableCell>{c.vendor_name ?? "-"}</TableCell>
                        <TableCell>{formatAmount(c.invoice_amount, c.currency)}</TableCell>
                        <TableCell>
                          <StatusChip status={c.status} kind="case" />
                        </TableCell>
                        <TableCell>
                          <StatusChip status={c.finance_status} kind="decision" />
                        </TableCell>
                        <TableCell>
                          <StatusChip status={c.audit_status} kind="decision" />
                        </TableCell>
                        <TableCell>{formatDateTime(c.updated_at)}</TableCell>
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

export default Dashboard;
