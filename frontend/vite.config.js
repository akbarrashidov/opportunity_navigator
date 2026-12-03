import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Served by nginx at https://opportunity-navigator.kvark.uz/app/ ; API at /api/ (Django).
export default defineConfig({
  base: "/app/",
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8002" } },
});
