import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// During development the API runs separately on :8080.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:8080",
      "/epg.xml": "http://localhost:8080",
    },
  },
  build: { outDir: "dist", sourcemap: false },
});
