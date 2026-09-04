// Derived from whatever host/IP was used to load THIS page, not hardcoded -
// a laptop on the LAN reaching the frontend via the host machine's IP
// (e.g. http://192.168.18.85:5173) must call the backend at that SAME IP,
// not 127.0.0.1 (which would resolve to that laptop's own loopback, where
// nothing is listening). Falls back to 127.0.0.1 only when there's no
// browser location at all (e.g. a non-browser test environment).
const CURRENT_HOST =
  typeof window !== "undefined" && window.location?.hostname
    ? window.location.hostname
    : "127.0.0.1";

export const API_BASE_URL = `http://${CURRENT_HOST}:8000`;
