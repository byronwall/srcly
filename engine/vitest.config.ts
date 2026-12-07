import { configDefaults, defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "node",
    // The example roots are analysis input; a fixture's test file is not a suite.
    exclude: [...configDefaults.exclude, "examples/**"],
  },
});
