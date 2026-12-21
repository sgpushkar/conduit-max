import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  resolve: { dedupe: ["react", "react-dom", "lucide-react"] },
  server: { fs: { allow: [".", "../sukant/console", "../sukant/fixtures/outcomes.json"] } },
  build: { chunkSizeWarningLimit: 1500 },
});
