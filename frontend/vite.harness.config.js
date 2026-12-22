import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
// Dev-only harness (not part of the product build): serves the NetApp / VMware consoles against the real engines.
export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.HARNESS_PORT || 5199), strictPort: true,
    proxy: { '/api': { target: `http://127.0.0.1:${process.env.HARNESS_API_PORT || 8765}`, changeOrigin: true } },
  },
})
