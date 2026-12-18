import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Same origin as the API in dev: Vite proxies /api (including the SSE stream) and /admin to Django.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: false },
      "/admin": { target: "http://127.0.0.1:8000", changeOrigin: false },
      "/static": { target: "http://127.0.0.1:8000", changeOrigin: false },
    },
  },
});
