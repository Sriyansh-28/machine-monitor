import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const service = "http://127.0.0.1:8010";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/v1": service, "/demo": service } },
});
