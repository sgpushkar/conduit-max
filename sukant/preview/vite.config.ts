import path from "node:path";

const viewrNodeModules = path.resolve(__dirname, "../../viewr/node_modules");

// Test-only local visual sandbox config (NOT a production frontend app).
export default {
  root: __dirname,
  cacheDir: path.resolve(__dirname, "../.vite-preview-cache"),
  esbuild: {
    jsx: "automatic",
  },
  resolve: {
    alias: {
      react: path.resolve(viewrNodeModules, "react"),
      "react-dom": path.resolve(viewrNodeModules, "react-dom"),
      "react/jsx-runtime": path.resolve(viewrNodeModules, "react/jsx-runtime.js"),
      "react/jsx-dev-runtime": path.resolve(viewrNodeModules, "react/jsx-dev-runtime.js"),
      "lucide-react": path.resolve(viewrNodeModules, "lucide-react"),
    },
  },
  server: {
    port: 5174,
    fs: {
      allow: [path.resolve(__dirname, ".."), path.resolve(__dirname, "../../viewr/node_modules")],
    },
  },
};
