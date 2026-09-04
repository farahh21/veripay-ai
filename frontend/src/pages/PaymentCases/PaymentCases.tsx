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
import TextField from "@mui/material/TextField";
import MenuItem from "@mui/material/MenuItem";
import Button from "@mui/material/Button";
import InputAdornment from "@mui/material/InputAdornment";
import SearchIcon from "@mui/icons-material/Search";

import { getCases, ApiError } from "../../services/api";
import type { CaseListItem } from "../../types/case";
import { LoadingState, ErrorState, EmptyState } from "../../components/AsyncState/AsyncState";
import StatusChip from "../../components/StatusChip/StatusChip";
import { formatAmount, formatDateTime } from "../../utils/format";

const STATUS_FILTERS = ["All", "Draft", "Verification Pending", "Verified", "Needs Review", "Finance Approved", "Finance Rejected", "Audit Approved", "Audit Rejected"];

function PaymentCases() {
  const navigate = useNavigate();
  const [cases, setCases] = useState<CaseListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("All");

  useEffect(() => {
    getCases()
      .then(setCases)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Failed to load payment cases."))
      .finally(() => setLoading(false));
  }, []);

  const filtered = useMemo(() => {
    return cases.filter((c) => {
      if (statusFilter !== "All" && c.status !== statusFilter) return false;
      if (!search.trim()) return true;
      const q = search.trim().toLowerCase();
      return (
        c.case_number.toLowerCase().includes(q) ||
        (c.vendor_name ?? "").toLowerCase().includes(q) ||
        (c.request_number ?? "").toLowerCase().includes(q) ||
        (c.invoice_number ?? "").toLowerCase().includes(q)
      );
    });
  }, [cases, search, statusFilter]);

  // Typing a request number (or case/vendor/invoice number) and pressing
  // Enter jumps straight to that case instead of just narrowing the list -
  // once the search text pins it down to exactly one match, there's
  // nothing left to choose between, so open it directly.
  const handleSearchKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" && filtered.length === 1) {
      navigate(`/cases/${filtered[0].id}`);
    }
  };

  return (
    <Box>
      <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", mb: 3 }}>
        <Box>
          <Typography variant="h1">Payment Cases</Typography>
          <Typography variant="subtitle1">All verification cases, their AI score, and approval status.</Typography>
        </Box>
        <Button variant="contained" onClick={() => navigate("/new-verification")}>
          New Verification
        </Button>
      </Box>

      {loading && <LoadingState label="Loading payment cases..." />}
      {error && <ErrorState message={error} />}

      {!loading && !error && (
        <Card sx={{ p: 0 }}>
          <Box sx={{ p: 2.5, display: "flex", gap: 2, flexWrap: "wrap" }}>
            <TextField
              size="small"
              placeholder="Search by request no., case, vendor, or invoice number - press Enter to open"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={handleSearchKeyDown}
              sx={{ minWidth: 320 }}
              slotProps={{ input: { startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> } }}
            />
            <TextField size="small" select label="Status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} sx={{ minWidth: 200 }}>
              {STATUS_FILTERS.map((s) => (
                <MenuItem key={s} value={s}>
                  {s}
                </MenuItem>
              ))}
            </TextField>
          </Box>

          {filtered.length === 0 ? (
            <EmptyState title="No matching cases" description="Try a different search or filter, or start a new verification." />
          ) : (
            <TableContainer sx={{ overflowX: "auto" }}>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Case ID</TableCell>
                    <TableCell>Request No.</TableCell>
                    <TableCell>Vendor</TableCell>
                    <TableCell>Invoice</TableCell>
                    <TableCell>Amount</TableCell>
                    <TableCell>Documents</TableCell>
                    <TableCell>Score</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Finance</TableCell>
                    <TableCell>Audit</TableCell>
                    <TableCell>Updated</TableCell>
                    <TableCell />
                  </TableRow>
                </TableHead>
                <TableBody>
                  {filtered.map((c) => (
                    <TableRow key={c.id} hover sx={{ cursor: "pointer" }} onClick={() => navigate(`/cases/${c.id}`)}>
                      <TableCell sx={{ fontWeight: 700, fontFamily: "monospace", fontSize: "0.8rem" }}>{c.case_number}</TableCell>
                      <TableCell sx={{ fontFamily: "monospace", fontSize: "0.8rem" }}>{c.request_number ?? "-"}</TableCell>
                      <TableCell>{c.vendor_name ?? "-"}</TableCell>
                      <TableCell>{c.invoice_number ?? "-"}</TableCell>
                      <TableCell>{formatAmount(c.invoice_amount, c.currency)}</TableCell>
                      <TableCell>{c.documents_count}</TableCell>
                      <TableCell>{c.ai_score ? `${c.ai_score}%` : "-"}</TableCell>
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
                      <TableCell>
                        <Button size="small" onClick={(e) => { e.stopPropagation(); navigate(`/cases/${c.id}`); }}>
                          Open
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </Card>
      )}
    </Box>
  );
}

export default PaymentCases;
