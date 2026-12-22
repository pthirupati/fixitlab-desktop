import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";
export default mergeConfig(base, defineConfig({
  server: { port: 5741, strictPort: true, proxy: {
    "/api": { target: "http://127.0.0.1:8741", changeOrigin: true },
    "/ws": { target: "ws://127.0.0.1:8741", ws: true, changeOrigin: true },
    "/media": { target: "http://127.0.0.1:8741", changeOrigin: true } } },
}));
