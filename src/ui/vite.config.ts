import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Talks to the real Python backend (api/main.py from game/walking-twin) through /api.
// Start backend from repo root with: .venv/bin/uvicorn api.main:app --port 8000
const backend = {
  target: process.env.TWIN_API ?? "http://127.0.0.1:8000",
  changeOrigin: true,
  rewrite: (p: string) => p.replace(/^\/api/, ""),
};

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": backend,
    },
  },
  preview: {
    port: 4173,
    proxy: {
      "/api": backend,
    },
  },
});
