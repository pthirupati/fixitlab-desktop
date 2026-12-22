// Desktop build: same app, VITE_DESKTOP=1 so the desktop-only code paths are compiled in.
//   npm run build:desktop   ->  dist-desktop/  (served by the local backend)
import { defineConfig, mergeConfig } from "vite";
import base from "./vite.config.js";

export default mergeConfig(base, defineConfig({
  define: { "import.meta.env.VITE_DESKTOP": JSON.stringify("1") },
  build: { outDir: "dist-desktop", emptyOutDir: true },
  // Dev server for the desktop app: proxy to the local backend instead of docker's `backend:8000`.
  server: {
    proxy: {
      "/api": { target: "http://127.0.0.1:8765", changeOrigin: true },
      "/ws": { target: "ws://127.0.0.1:8765", ws: true, changeOrigin: true },
      "/media": { target: "http://127.0.0.1:8765", changeOrigin: true },
    },
  },
}));
