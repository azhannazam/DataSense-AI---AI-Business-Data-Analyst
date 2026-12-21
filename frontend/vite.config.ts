import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const backend = `http://127.0.0.1:${process.env.BACKEND_PORT ?? 8000}`;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { host: "127.0.0.1", port: 3000, proxy: { "/api": backend } },
  preview: { host: "127.0.0.1", port: 3000, proxy: { "/api": backend } },
  build: { chunkSizeWarningLimit: 900 },
  test: { environment: "jsdom", setupFiles: "./src/test/setup.ts", css: false },
});
