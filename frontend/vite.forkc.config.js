// Fork C local harness only (not committed): proxy to the local backend on 8743, serve on 5743.
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5743, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8743", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8743", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8743", changeOrigin: true } } },
}));
