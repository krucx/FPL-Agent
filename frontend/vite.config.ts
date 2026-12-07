import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { host: "127.0.0.1", proxy: { "/api": "http://127.0.0.1:8080" } },
  test: { environment: "jsdom", environmentOptions: { jsdom: { url: "http://localhost/" } }, exclude: ["e2e/**", "node_modules/**"], setupFiles: ["./src/test-setup.ts"] },
});
