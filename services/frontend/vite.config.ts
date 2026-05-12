import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dashboard is single-user local; only need to proxy /api + /ws to the
// FastAPI service. The api-service already has CORS allow-list for :5173,
// but the proxy keeps cookies / origin headers simple.
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
      "/ws": {
        target: "ws://localhost:8000",
        ws: true,
      },
    },
  },
  build: {
    sourcemap: true,
  },
});
