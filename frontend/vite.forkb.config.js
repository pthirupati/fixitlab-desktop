// Local only (not committed): fork B proxy to the local backend on 8742.
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5742, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8742", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8742", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8742", changeOrigin: true } } },
}));
