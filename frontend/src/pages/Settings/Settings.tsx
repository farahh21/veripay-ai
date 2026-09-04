import { useEffect, useState } from "react";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import Card from "@mui/material/Card";
import Stack from "@mui/material/Stack";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import IconButton from "@mui/material/IconButton";
import Alert from "@mui/material/Alert";
import CircularProgress from "@mui/material/CircularProgress";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutlineOutlined";
import ArrowRightAltIcon from "@mui/icons-material/ArrowRightAlt";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { getVendorAliases, createVendorAlias, deleteVendorAlias, ApiError } from "../../services/api";
import type { VendorAlias } from "../../types/settings";
import { API_BASE_URL } from "../../utils/constants";

function Settings() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const [aliases, setAliases] = useState<VendorAlias[]>([]);
  const [loading, setLoading] = useState(true);
  const [aliasName, setAliasName] = useState("");
  const [canonicalName, setCanonicalName] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    getVendorAliases()
      .then(setAliases)
      .catch(() => setError("Could not load vendor aliases."))
      .finally(() => setLoading(false));
  }, []);

  function handleLogout() {
    logout();
    navigate("/login");
  }

  async function handleAddAlias() {
    setError("");
    if (!aliasName.trim() || !canonicalName.trim()) {
      setError("Enter both names.");
      return;
    }
    setSubmitting(true);
    try {
      const created = await createVendorAlias(aliasName, canonicalName);
      setAliases((prev) => [...prev, created].sort((a, b) => a.canonical_name.localeCompare(b.canonical_name)));
      setAliasName("");
      setCanonicalName("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add this alias.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDelete(id: number) {
    try {
      await deleteVendorAlias(id);
      setAliases((prev) => prev.filter((a) => a.id !== id));
    } catch {
      setError("Could not remove this alias.");
    }
  }

  return (
    <Box sx={{ maxWidth: 720 }}>
      <Typography variant="h1">Settings</Typography>
      <Typography variant="subtitle1" sx={{ mb: 3 }}>System preferences for the VeriPay AI portal.</Typography>

      <Stack spacing={2}>
        <Card sx={{ p: 3 }}>
          <Typography variant="h4" sx={{ mb: 1 }}>Account</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 0.5 }}>
            Signed in as <strong>{user?.name}</strong> ({user?.email}).
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Finance and Audit decisions you record are attributed to this account.
          </Typography>
          <Button variant="outlined" color="error" onClick={handleLogout}>
            Log out
          </Button>
        </Card>

        <Card sx={{ p: 3 }}>
          <Typography variant="h4" sx={{ mb: 0.5 }}>Vendor Aliases</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Some vendors are written differently across documents (e.g. a subsidiary's local-market suffix, like
            "SEA HAWK SHIPPING LINE" vs "SEA HAWK SHIPPING LINE PAKISTAN"). Register the pairs you know are the same
            vendor here, and verification will treat them as a match from then on - it never guesses this on its own.
          </Typography>

          {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} sx={{ mb: 2, alignItems: { sm: "center" } }}>
            <TextField
              label="This name..."
              size="small"
              fullWidth
              value={aliasName}
              onChange={(e) => setAliasName(e.target.value)}
              placeholder="SEA HAWK SHIPPING LINE"
            />
            <ArrowRightAltIcon sx={{ color: "text.secondary", display: { xs: "none", sm: "block" } }} />
            <TextField
              label="...is the same vendor as this name"
              size="small"
              fullWidth
              value={canonicalName}
              onChange={(e) => setCanonicalName(e.target.value)}
              placeholder="SEA HAWK SHIPPING LINE PAKISTAN"
            />
            <Button variant="contained" onClick={handleAddAlias} disabled={submitting} sx={{ flexShrink: 0 }}>
              Add
            </Button>
          </Stack>

          {loading ? (
            <CircularProgress size={20} />
          ) : aliases.length === 0 ? (
            <Typography variant="body2" color="text.secondary">
              No vendor aliases registered yet.
            </Typography>
          ) : (
            <Stack spacing={1}>
              {aliases.map((a) => (
                <Stack
                  key={a.id}
                  direction="row"
                  spacing={1}
                  sx={{ alignItems: "center", p: 1, borderRadius: 1, bgcolor: "background.default" }}
                >
                  <Typography variant="body2" sx={{ flex: 1 }}>
                    <strong>{a.alias_name}</strong>
                  </Typography>
                  <ArrowRightAltIcon fontSize="small" sx={{ color: "text.secondary" }} />
                  <Typography variant="body2" sx={{ flex: 1 }}>
                    {a.canonical_name}
                  </Typography>
                  <IconButton size="small" onClick={() => handleDelete(a.id)} aria-label="Remove alias">
                    <DeleteOutlineIcon fontSize="small" />
                  </IconButton>
                </Stack>
              ))}
            </Stack>
          )}
        </Card>

        <Card sx={{ p: 3 }}>
          <Typography variant="h4" sx={{ mb: 1 }}>Backend Connection</Typography>
          <Typography variant="body2" color="text.secondary">
            The portal talks to the VeriPay AI API at {API_BASE_URL}. Case data, documents, and verification
            history are stored there, not in this browser.
          </Typography>
        </Card>
      </Stack>
    </Box>
  );
}

export default Settings;
