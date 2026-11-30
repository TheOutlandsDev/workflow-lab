import { defineConfig } from "vite";

// Local synthetic API only. Do not use this as production network configuration.
export default defineConfig({
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api/v1": "http://127.0.0.1:8000",
    },
  },
});
