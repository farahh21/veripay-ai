import { useState } from "react";
import { useNavigate, Link as RouterLink, Navigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import TextField from "@mui/material/TextField";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Alert from "@mui/material/Alert";
import Link from "@mui/material/Link";
import { useAuth } from "../../context/AuthContext";
import { ApiError } from "../../services/api";
import BrandMark from "../../components/BrandMark/BrandMark";

function Login() {
  const navigate = useNavigate();
  const { user, login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) {
    return <Navigate to="/dashboard" replace />;
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      navigate("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not sign in. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Box
      sx={{
        height: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        backgroundImage: "radial-gradient(circle at 20% 20%, #223357 0%, #0F1930 55%, #0A1220 100%)",
      }}
    >
      <Paper elevation={0} sx={{ width: 400, p: 5, borderRadius: 4, boxShadow: "0 20px 60px rgba(0,0,0,0.35)" }}>
        <Box sx={{ mb: 4 }}>
          <BrandMark tagline="Accounts Payable Verification & Approval" />
        </Box>

        <Stack component="form" spacing={2.5} onSubmit={handleSubmit}>
          {error && <Alert severity="error">{error}</Alert>}
          <TextField
            label="Email"
            type="email"
            fullWidth
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoFocus
          />
          <TextField
            label="Password"
            type="password"
            fullWidth
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <Button type="submit" variant="contained" size="large" fullWidth disabled={submitting}>
            {submitting ? "Signing in..." : "Sign in"}
          </Button>
          <Typography variant="body2" sx={{ textAlign: "center" }}>
            Don't have an account? <Link component={RouterLink} to="/signup">Create one</Link>
          </Typography>
        </Stack>
      </Paper>
    </Box>
  );
}

export default Login;
