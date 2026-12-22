// Local wave-2 terraform agent only (not committed): same app, proxy to the local backend on 8733.
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5733, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8733", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8733", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8733", changeOrigin: true } } },
}));
