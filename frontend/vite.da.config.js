// Local only (not committed): data/AI wave-2 agent, ports 5751 -> 8751.
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5751, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8751", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8751", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8751", changeOrigin: true } } },
}));
