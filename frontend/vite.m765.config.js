// Local demo only (not committed): same app, proxy to the local demo backend on 8765.
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5765, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8765", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8765", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8765", changeOrigin: true } } },
}));
