import path from "node:path";

const viewrNodeModules = path.resolve(__dirname, "../viewr/node_modules");

export default {
  root: __dirname,
  cacheDir: path.resolve(__dirname, ".vitest-cache"),
  resolve: {
    alias: {
      react: path.resolve(viewrNodeModules, "react"),
      "react-dom": path.resolve(viewrNodeModules, "react-dom"),
      "react/jsx-runtime": path.resolve(viewrNodeModules, "react/jsx-runtime.js"),
      "react/jsx-dev-runtime": path.resolve(viewrNodeModules, "react/jsx-dev-runtime.js"),
      "@testing-library/react": path.resolve(viewrNodeModules, "@testing-library/react"),
      "@testing-library/jest-dom/vitest": path.resolve(
        viewrNodeModules,
        "@testing-library/jest-dom/vitest.js"
      ),
      "lucide-react": path.resolve(viewrNodeModules, "lucide-react"),
    },
  },
  test: {
    environment: "jsdom",
    globals: false,
    include: ["tests/**/*.test.{ts,tsx}", "console/**/*.test.{ts,tsx}"],
    clearMocks: true,
    restoreMocks: true,
  },
};
