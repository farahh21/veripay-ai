import { createTheme } from "@mui/material/styles";

const theme = createTheme({
  palette: {
    mode: "light",
    primary: {
      main: "#1B2A4A",
      light: "#2F4470",
      dark: "#0F1930",
      contrastText: "#ffffff",
    },
    secondary: {
      main: "#0EA5A0",
      light: "#E3F7F5",
      dark: "#0A7A76",
      contrastText: "#ffffff",
    },
    success: { main: "#0F9D58", light: "#E5F6EC" },
    error: { main: "#D6403A", light: "#FCEAE9" },
    warning: { main: "#C17F00", light: "#FDF1DC" },
    info: { main: "#2F6FE4", light: "#E9F0FE" },
    background: {
      default: "#F4F6FA",
      paper: "#ffffff",
    },
    text: {
      primary: "#151E33",
      secondary: "#5E6B82",
    },
    divider: "#E4E9F1",
  },
  shape: {
    borderRadius: 12,
  },
  typography: {
    fontFamily: '"Inter", "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, Helvetica, Arial, sans-serif',
    h1: { fontSize: "1.9rem", fontWeight: 800, letterSpacing: "-0.01em" },
    h2: { fontSize: "1.5rem", fontWeight: 700, letterSpacing: "-0.01em" },
    h3: { fontSize: "1.2rem", fontWeight: 700 },
    h4: { fontSize: "1.05rem", fontWeight: 700 },
    subtitle1: { fontSize: "0.95rem", color: "#5E6B82" },
    body2: { fontSize: "0.875rem" },
    button: { textTransform: "none", fontWeight: 600 },
  },
  components: {
    MuiPaper: {
      styleOverrides: {
        root: { backgroundImage: "none" },
      },
    },
    MuiCard: {
      styleOverrides: {
        root: {
          border: "1px solid #E4E9F1",
          boxShadow: "0 1px 2px rgba(16,24,40,0.04), 0 1px 12px rgba(16,24,40,0.03)",
          transition: "box-shadow 0.2s ease, transform 0.2s ease",
        },
      },
    },
    MuiButton: {
      styleOverrides: {
        root: {
          borderRadius: 9,
          paddingTop: 8,
          paddingBottom: 8,
        },
      },
      variants: [
        {
          props: { variant: "contained", color: "primary" },
          style: {
            backgroundImage: "linear-gradient(135deg, #223357 0%, #1B2A4A 100%)",
            boxShadow: "0 2px 8px rgba(27,42,74,0.28)",
            "&:hover": {
              backgroundImage: "linear-gradient(135deg, #2A3D66 0%, #223357 100%)",
              boxShadow: "0 4px 14px rgba(27,42,74,0.34)",
            },
          },
        },
      ],
    },
    MuiChip: {
      styleOverrides: {
        root: { fontWeight: 700, borderRadius: 7 },
      },
    },
    MuiTableCell: {
      styleOverrides: {
        head: {
          fontSize: "0.72rem",
          fontWeight: 700,
          letterSpacing: "0.04em",
          textTransform: "uppercase",
          color: "#5E6B82",
          backgroundColor: "#F8FAFC",
        },
      },
    },
    MuiTableRow: {
      styleOverrides: {
        root: {
          "&:hover": { backgroundColor: "#F8FAFC" },
        },
      },
    },
  },
});

export default theme;
