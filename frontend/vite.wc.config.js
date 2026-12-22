// Local only (not committed): proxy to the networking fork's backend on 8764.
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5764, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8764", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8764", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8764", changeOrigin: true } } },
}));
