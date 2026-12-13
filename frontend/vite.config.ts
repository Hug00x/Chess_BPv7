import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Em desenvolvimento, o Vite reencaminha a API para o backend do jogador escolhido
// (BACKEND_URL, por omissão a Terra em 127.0.0.1:8001).
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8001";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: backend, ws: true, changeOrigin: true },
    },
  },
  build: { target: "es2022", sourcemap: true },
});
