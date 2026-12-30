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
  // The browsers Vite 5 built for: newer versions of Vite leave more of the older ones out.
  build: { outDir: "dist", sourcemap: false, target: ["es2020", "edge88", "firefox78", "chrome87", "safari14"] },
});
