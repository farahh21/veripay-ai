import { Link, useLocation } from "react-router-dom";
import Box from "@mui/material/Box";
import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Typography from "@mui/material/Typography";
import DashboardIcon from "@mui/icons-material/SpaceDashboardOutlined";
import CasesIcon from "@mui/icons-material/FolderOpenOutlined";
import NewCaseIcon from "@mui/icons-material/NoteAddOutlined";
import ReportsIcon from "@mui/icons-material/InsightsOutlined";
import SettingsIcon from "@mui/icons-material/SettingsOutlined";
import VerifiedRoundedIcon from "@mui/icons-material/VerifiedRounded";

export const SIDEBAR_WIDTH = 248;

const menu = [
  { title: "Dashboard", path: "/dashboard", icon: <DashboardIcon /> },
  { title: "Payment Cases", path: "/payment-cases", icon: <CasesIcon /> },
  { title: "New Verification", path: "/new-verification", icon: <NewCaseIcon /> },
  { title: "Reports", path: "/reports", icon: <ReportsIcon /> },
  { title: "Settings", path: "/settings", icon: <SettingsIcon /> },
];

function Sidebar() {
  const location = useLocation();

  return (
    <Box
      component="aside"
      sx={{
        width: SIDEBAR_WIDTH,
        flexShrink: 0,
        height: "100vh",
        position: "sticky",
        top: 0,
        bgcolor: "primary.dark",
        color: "#fff",
        display: "flex",
        flexDirection: "column",
        py: 3,
      }}
    >
      <Box sx={{ px: 3, mb: 4, display: "flex", alignItems: "center", gap: 1.25 }}>
        <Box
          sx={{
            width: 38,
            height: 38,
            borderRadius: 2.5,
            flexShrink: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            backgroundImage: "linear-gradient(135deg, #0EA5A0 0%, #0A7A76 100%)",
            boxShadow: "0 2px 10px rgba(14,165,160,0.45)",
          }}
        >
          <VerifiedRoundedIcon sx={{ color: "#fff", fontSize: 22 }} />
        </Box>
        <Box>
          <Typography variant="h3" sx={{ color: "#fff", fontWeight: 800, letterSpacing: "-0.02em", lineHeight: 1.15 }}>
            VeriPay <Box component="span" sx={{ color: "#2FD9D0" }}>AI</Box>
          </Typography>
          <Typography variant="caption" sx={{ color: "rgba(255,255,255,0.55)" }}>
            Accounts Payable Verification
          </Typography>
        </Box>
      </Box>

      <List sx={{ px: 1.5, display: "flex", flexDirection: "column", gap: 0.5 }}>
        {menu.map((item) => {
          const isActive = location.pathname === item.path;
          return (
            <ListItemButton
              key={item.path}
              component={Link}
              to={item.path}
              sx={{
                borderRadius: 2,
                color: "rgba(255,255,255,0.85)",
                bgcolor: isActive ? "rgba(14,165,160,0.18)" : "transparent",
                borderLeft: "3px solid",
                borderLeftColor: isActive ? "#2FD9D0" : "transparent",
                pl: 1.6,
                ...(isActive && { color: "#fff" }),
                "&:hover": { bgcolor: "rgba(255,255,255,0.08)" },
              }}
            >
              <ListItemIcon sx={{ color: isActive ? "#2FD9D0" : "inherit", minWidth: 36 }}>{item.icon}</ListItemIcon>
              <ListItemText slotProps={{ primary: { sx: { fontSize: "0.9rem", fontWeight: 600 } } }}>{item.title}</ListItemText>
            </ListItemButton>
          );
        })}
      </List>
    </Box>
  );
}

export default Sidebar;
