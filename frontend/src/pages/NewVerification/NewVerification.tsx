import { useState } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import Card from "@mui/material/Card";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import LinearProgress from "@mui/material/LinearProgress";
import Alert from "@mui/material/Alert";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";
import TextField from "@mui/material/TextField";
import InsertDriveFileIcon from "@mui/icons-material/InsertDriveFileOutlined";
import CloseIcon from "@mui/icons-material/Close";

import UploadBox from "../../components/UploadBox/UploadBox";
import {
  createCase,
  createCaseFromEmail,
  uploadOracleDocument,
  submitOracleText,
  uploadOracleImage,
  uploadSupportingDocuments,
  runVerification,
  ApiError,
} from "../../services/api";

type OracleTab = "pdf" | "text" | "image";

function NewVerification() {
  const navigate = useNavigate();
  const [oracleTab, setOracleTab] = useState<OracleTab>("pdf");
  const [oracleFile, setOracleFile] = useState<File | null>(null);
  const [oracleImage, setOracleImage] = useState<File | null>(null);
  const [oracleText, setOracleText] = useState("");
  const [supportingFiles, setSupportingFiles] = useState<File[]>([]);
  const [step, setStep] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [emailError, setEmailError] = useState("");
  const [emailSubmitting, setEmailSubmitting] = useState(false);

  const handleEmailUpload = async (files: File[]) => {
    const file = files[0];
    if (!file) return;
    setEmailError("");
    setEmailSubmitting(true);
    try {
      const created = await createCaseFromEmail(file);
      navigate(`/cases/${created.id}`);
    } catch (err) {
      setEmailError(err instanceof ApiError ? err.message : "Could not process this email. Please try again.");
      setEmailSubmitting(false);
    }
  };

  const removeSupportingFile = (name: string) => setSupportingFiles((prev) => prev.filter((f) => f.name !== name));

  const oracleProvided = (oracleTab === "pdf" && oracleFile) || (oracleTab === "text" && oracleText.trim()) || (oracleTab === "image" && oracleImage);

  const handleSubmit = async () => {
    setError("");
    if (!oracleProvided) {
      setError("Please provide the Oracle payment information - upload the PDF, paste the text, or upload a screenshot.");
      return;
    }
    if (supportingFiles.length === 0) {
      setError("Please upload at least one supporting document.");
      return;
    }

    setSubmitting(true);
    try {
      setStep("Creating verification case...");
      const created = await createCase();

      setStep("Reading the Oracle payment information...");
      if (oracleTab === "pdf" && oracleFile) {
        await uploadOracleDocument(created.id, oracleFile);
      } else if (oracleTab === "text") {
        await submitOracleText(created.id, oracleText);
      } else if (oracleTab === "image" && oracleImage) {
        await uploadOracleImage(created.id, oracleImage);
      }

      setStep(`Uploading and reading ${supportingFiles.length} supporting document(s)...`);
      await uploadSupportingDocuments(created.id, supportingFiles);

      setStep("Running AI verification...");
      await runVerification(created.id);

      navigate(`/cases/${created.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Document processing failed. Please try again.");
      setSubmitting(false);
      setStep("");
    }
  };

  return (
    <Box sx={{ maxWidth: 760 }}>
      <Typography variant="h1">New Verification</Typography>
      <Typography variant="subtitle1" sx={{ mb: 3 }}>
        Provide the Oracle payment information exactly as received, plus every supporting document for this payment.
        Every new verification starts a completely independent case.
      </Typography>

      <Stack spacing={3}>
        <Card sx={{ p: 3, borderColor: "secondary.main", borderWidth: 1.5, borderStyle: "solid" }}>
          <Typography variant="h4" sx={{ mb: 0.5 }}>
            Quick Start: Upload an Email
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Have everything in one email - the Oracle payment details in the body, supporting documents attached?
            In Outlook: select the email in your inbox (not an attachment inside it) and use <strong>File → Save As</strong>
            (this saves it as <strong>.msg</strong> by default - no format menu to fight with). Then drop that file here.
            The Oracle information and every PDF attachment are extracted and verified automatically - no need to fill
            in the sections below. (.eml files, e.g. from Gmail's "Download message", work too.)
          </Typography>
          {emailSubmitting ? (
            <Box sx={{ py: 2 }}>
              <LinearProgress sx={{ mb: 1, borderRadius: 1 }} />
              <Typography variant="body2" color="text.secondary">
                Reading the email and verifying...
              </Typography>
            </Box>
          ) : (
            <UploadBox label="Upload email (.msg or .eml)" hint="Drop the saved email file here, or click to browse" kind="email" onFiles={handleEmailUpload} />
          )}
          {emailError && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {emailError}
            </Alert>
          )}
        </Card>

        <Stack direction="row" spacing={2} sx={{ alignItems: "center" }}>
          <Box sx={{ flex: 1, height: "1px", bgcolor: "divider" }} />
          <Typography variant="body2" color="text.secondary">
            OR PROVIDE THEM SEPARATELY
          </Typography>
          <Box sx={{ flex: 1, height: "1px", bgcolor: "divider" }} />
        </Stack>

        <Card sx={{ p: 3 }}>
          <Typography variant="h4" sx={{ mb: 0.5 }}>
            1. Oracle Payment Source
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Choose whichever form the Oracle payment is available in - all three produce the same structured data
            before verification.
          </Typography>

          <Tabs value={oracleTab} onChange={(_e, v) => setOracleTab(v)} sx={{ mb: 2, minHeight: 40 }}>
            <Tab value="pdf" label="Upload PDF" sx={{ minHeight: 40 }} />
            <Tab value="text" label="Paste Text" sx={{ minHeight: 40 }} />
            <Tab value="image" label="Upload Screenshot" sx={{ minHeight: 40 }} />
          </Tabs>

          {oracleTab === "pdf" &&
            (oracleFile ? (
              <Chip icon={<InsertDriveFileIcon />} label={oracleFile.name} onDelete={() => setOracleFile(null)} deleteIcon={<CloseIcon />} variant="outlined" sx={{ maxWidth: "100%" }} />
            ) : (
              <UploadBox label="Upload Oracle document" hint="Drop the Oracle PDF here, or click to browse - uploaded exactly as exported" kind="pdf" onFiles={(files) => setOracleFile(files[0])} />
            ))}

          {oracleTab === "text" && (
            <TextField
              multiline
              minRows={6}
              fullWidth
              placeholder="Paste the Oracle payment details here (e.g. copied from the Oracle screen or a report export)..."
              value={oracleText}
              onChange={(e) => setOracleText(e.target.value)}
            />
          )}

          {oracleTab === "image" &&
            (oracleImage ? (
              <Chip icon={<InsertDriveFileIcon />} label={oracleImage.name} onDelete={() => setOracleImage(null)} deleteIcon={<CloseIcon />} variant="outlined" sx={{ maxWidth: "100%" }} />
            ) : (
              <UploadBox label="Upload screenshot" hint="A screenshot or photo of the Oracle payment screen - OCR runs automatically" kind="image" onFiles={(files) => setOracleImage(files[0])} />
            ))}
        </Card>

        <Card sx={{ p: 3 }}>
          <Typography variant="h4" sx={{ mb: 0.5 }}>
            2. Supporting Documents
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Invoices, HBL/HAWB, MBL/MAWB, debit notes, packing lists, or any other relevant document - including a rate-negotiation
            email thread (.msg/.eml) for Buying Rate verification. Upload as many as apply - all of them are searched together
            during verification.
          </Typography>
          <UploadBox
            label="Upload supporting documents"
            hint="Drop one or more PDFs (or a .msg/.eml correspondence) here, or click to browse"
            kind="pdf-and-email"
            multiple
            onFiles={(files) => setSupportingFiles((prev) => [...prev, ...files.filter((f) => !prev.some((p) => p.name === f.name))])}
          />
          {supportingFiles.length > 0 && (
            <Stack direction="row" sx={{ mt: 2, flexWrap: "wrap", gap: 1 }}>
              {supportingFiles.map((file) => (
                <Chip key={file.name} icon={<InsertDriveFileIcon />} label={file.name} onDelete={() => removeSupportingFile(file.name)} deleteIcon={<CloseIcon />} variant="outlined" />
              ))}
            </Stack>
          )}
        </Card>

        {error && <Alert severity="error">{error}</Alert>}

        {submitting && (
          <Box>
            <LinearProgress sx={{ mb: 1, borderRadius: 1 }} />
            <Typography variant="body2" color="text.secondary">
              {step}
            </Typography>
          </Box>
        )}

        <Button variant="contained" size="large" onClick={handleSubmit} disabled={submitting}>
          {submitting ? "Processing..." : "Start AI Verification"}
        </Button>
      </Stack>
    </Box>
  );
}

export default NewVerification;
