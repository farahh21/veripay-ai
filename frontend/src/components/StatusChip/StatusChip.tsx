import Chip from "@mui/material/Chip";
import CheckCircleIcon from "@mui/icons-material/CheckCircle";
import CancelIcon from "@mui/icons-material/Cancel";
import HelpIcon from "@mui/icons-material/Help";
import RemoveCircleOutlineIcon from "@mui/icons-material/RemoveCircleOutlined";
import HourglassEmptyIcon from "@mui/icons-material/HourglassEmpty";
import ReportProblemIcon from "@mui/icons-material/ReportProblemOutlined";

type Kind = "verification" | "decision" | "case";

interface StatusChipProps {
  status: string;
  kind?: Kind;
}

const VERIFICATION_MAP: Record<string, { label: string; color: "success" | "error" | "warning" | "secondary" | "default"; icon: React.ReactElement }> = {
  MATCHED: { label: "Matched", color: "success", icon: <CheckCircleIcon fontSize="small" /> },
  MISMATCH: { label: "Mismatch", color: "error", icon: <CancelIcon fontSize="small" /> },
  MISSING: { label: "Missing", color: "warning", icon: <HelpIcon fontSize="small" /> },
  NEEDS_REVIEW: { label: "Needs Review", color: "secondary", icon: <ReportProblemIcon fontSize="small" /> },
  "N/A": { label: "N/A", color: "default", icon: <RemoveCircleOutlineIcon fontSize="small" /> },
  UNABLE_TO_VERIFY: { label: "Unable to Verify", color: "secondary", icon: <HelpIcon fontSize="small" /> },
};

const DECISION_MAP: Record<string, { label: string; color: "success" | "error" | "warning" }> = {
  Pending: { label: "Pending", color: "warning" },
  Approved: { label: "Approved", color: "success" },
  Rejected: { label: "Rejected", color: "error" },
};

const CASE_STATUS_MAP: Record<string, { label: string; color: "success" | "error" | "warning" | "info" | "default" }> = {
  Draft: { label: "Draft", color: "default" },
  "Verification Pending": { label: "Verification Pending", color: "info" },
  Verified: { label: "Verified", color: "success" },
  "Needs Review": { label: "Needs Review", color: "warning" },
  "Finance Approved": { label: "Finance Approved", color: "success" },
  "Finance Rejected": { label: "Finance Rejected", color: "error" },
  "Audit Approved": { label: "Audit Approved", color: "success" },
  "Audit Rejected": { label: "Audit Rejected", color: "error" },
};

function StatusChip({ status, kind = "decision" }: StatusChipProps) {
  if (kind === "verification") {
    const conf = VERIFICATION_MAP[status] ?? { label: status, color: "default" as const, icon: <HelpIcon fontSize="small" /> };
    return <Chip size="small" icon={conf.icon} label={conf.label} color={conf.color === "default" ? undefined : conf.color} variant={conf.color === "default" ? "outlined" : "filled"} />;
  }

  if (kind === "case") {
    const conf = CASE_STATUS_MAP[status] ?? { label: status, color: "default" as const };
    return <Chip size="small" label={conf.label} color={conf.color === "default" ? undefined : conf.color} variant={conf.color === "default" || conf.color === "info" ? "outlined" : "filled"} />;
  }

  const conf = DECISION_MAP[status] ?? { label: status, color: "warning" as const };
  return (
    <Chip
      size="small"
      icon={conf.color === "warning" ? <HourglassEmptyIcon fontSize="small" /> : undefined}
      label={conf.label}
      color={conf.color}
      variant={conf.color === "warning" ? "outlined" : "filled"}
    />
  );
}

export default StatusChip;
