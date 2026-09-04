import { useRef, useState } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import UploadFileIcon from "@mui/icons-material/UploadFileOutlined";
import ImageIcon from "@mui/icons-material/ImageOutlined";
import MailOutlineIcon from "@mui/icons-material/MailOutlineOutlined";

interface UploadBoxProps {
  label: string;
  hint: string;
  multiple?: boolean;
  kind?: "pdf" | "image" | "email" | "pdf-and-email";
  onFiles: (files: File[]) => void;
}

const KIND_CONFIG = {
  pdf: {
    accept: "application/pdf,.pdf",
    icon: UploadFileIcon,
    matches: (f: File) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf"),
  },
  image: {
    accept: "image/png,image/jpeg,image/webp,image/bmp,image/tiff,.png,.jpg,.jpeg,.webp,.bmp,.tiff",
    icon: ImageIcon,
    matches: (f: File) => f.type.startsWith("image/") || /\.(png|jpe?g|webp|bmp|tiff)$/i.test(f.name),
  },
  email: {
    accept: "message/rfc822,.eml,.msg,application/vnd.ms-outlook",
    icon: MailOutlineIcon,
    matches: (f: File) => /\.(eml|msg)$/i.test(f.name),
  },
  // Supporting documents: normally PDFs, but a rate-negotiation
  // correspondence (e.g. "BUYING.msg") is also valid evidence - Buying
  // Rate verification specifically looks for this shape among them.
  "pdf-and-email": {
    accept: "application/pdf,.pdf,message/rfc822,.eml,.msg,application/vnd.ms-outlook",
    icon: UploadFileIcon,
    matches: (f: File) => f.type === "application/pdf" || /\.(pdf|eml|msg)$/i.test(f.name),
  },
};

function UploadBox({ label, hint, multiple = false, kind = "pdf", onFiles }: UploadBoxProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const config = KIND_CONFIG[kind];
  const Icon = config.icon;

  const handleFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const matched = Array.from(fileList).filter(config.matches);
    if (matched.length > 0) onFiles(matched);
  };

  return (
    <Box
      onClick={() => inputRef.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        handleFiles(e.dataTransfer.files);
      }}
      sx={{
        border: "2px dashed",
        borderColor: dragOver ? "primary.main" : "divider",
        borderRadius: 2,
        bgcolor: dragOver ? "primary.light" : "background.paper",
        p: 3,
        textAlign: "center",
        cursor: "pointer",
        transition: "border-color .15s ease, background-color .15s ease",
        "&:hover": { borderColor: "primary.main" },
      }}
    >
      <input
        ref={inputRef}
        type="file"
        accept={config.accept}
        multiple={multiple}
        hidden
        onChange={(e) => {
          handleFiles(e.target.files);
          e.target.value = "";
        }}
      />
      <Icon sx={{ fontSize: 32, color: "primary.main", mb: 1 }} />
      <Typography variant="body1" sx={{ fontWeight: 700 }}>
        {label}
      </Typography>
      <Typography variant="body2" color="text.secondary">
        {hint}
      </Typography>
    </Box>
  );
}

export default UploadBox;
