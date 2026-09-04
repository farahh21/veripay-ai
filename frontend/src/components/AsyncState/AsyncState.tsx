import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Alert from "@mui/material/Alert";
import Typography from "@mui/material/Typography";

export function LoadingState({ label = "Loading..." }: { label?: string }) {
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, py: 6, justifyContent: "center", color: "text.secondary" }}>
      <CircularProgress size={22} thickness={4} />
      <Typography variant="body2">{label}</Typography>
    </Box>
  );
}

export function ErrorState({ message }: { message: string }) {
  return (
    <Alert severity="error" variant="outlined" sx={{ my: 2 }}>
      {message}
    </Alert>
  );
}

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <Box sx={{ textAlign: "center", py: 6, color: "text.secondary" }}>
      <Typography variant="body1" sx={{ fontWeight: 700, mb: 0.5 }}>
        {title}
      </Typography>
      {description && <Typography variant="body2">{description}</Typography>}
    </Box>
  );
}
