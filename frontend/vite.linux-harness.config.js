/* global process */
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
// Dev-only harness (not part of the product build): serves frontend/harness/linux-harness.html against a local Daphne
// (REST + the real /ws/terminal/ websocket) so graded Linux / shell-script labs can be solved through the real terminal.
const api = `http://127.0.0.1:${process.env.HARNESS_API_PORT || 8830}`
export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.HARNESS_PORT || 5330), strictPort: true,
    proxy: { '/api': { target: api, changeOrigin: true }, '/ws': { target: api.replace('http', 'ws'), ws: true, changeOrigin: true } },
  },
})
