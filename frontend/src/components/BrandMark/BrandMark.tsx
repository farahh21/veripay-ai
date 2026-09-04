import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import VerifiedRoundedIcon from "@mui/icons-material/VerifiedRounded";

function BrandMark({ tagline }: { tagline?: string }) {
  return (
    <Box sx={{ textAlign: "center" }}>
      <Box
        sx={{
          width: 56,
          height: 56,
          mx: "auto",
          mb: 2,
          borderRadius: 3,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          backgroundImage: "linear-gradient(135deg, #0EA5A0 0%, #0A7A76 100%)",
          boxShadow: "0 4px 16px rgba(14,165,160,0.4)",
        }}
      >
        <VerifiedRoundedIcon sx={{ color: "#fff", fontSize: 30 }} />
      </Box>
      <Typography variant="h1" sx={{ fontSize: "1.6rem" }}>
        VeriPay <Box component="span" sx={{ color: "secondary.main" }}>AI</Box>
      </Typography>
      {tagline && (
        <Typography variant="subtitle1" sx={{ mt: 0.25 }}>
          {tagline}
        </Typography>
      )}
    </Box>
  );
}

export default BrandMark;
