import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Binds to all network interfaces (0.0.0.0), not just localhost, so
    // other machines on the same LAN can reach this dev server via the
    // host machine's own IP address.
    host: true,
  },
})
