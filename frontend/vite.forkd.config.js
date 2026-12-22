// Local only, not committed (fork D).
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5744, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8744", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8744", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8744", changeOrigin: true } } },
}));
