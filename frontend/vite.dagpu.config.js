// Local only (not committed): data/AI gpu agent, ports 5754 -> 8754.
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5754, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8754", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8754", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8754", changeOrigin: true } } },
}));
