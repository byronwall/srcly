import { defineConfig } from "vite";
import solid from "vite-plugin-solid";

export default defineConfig({
  base: "/srcly/",
  plugins: [solid()],
  ssr: { noExternal: ["lucide-solid"] },
  // The changelog page reads ../CHANGELOG.md, and the reference pages read ../docs.
  server: { fs: { allow: [".."] } },
  build: { target: "es2022" },
});
