import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  define: { "process.env.NODE_ENV": JSON.stringify("production"), "process.env.DEBUG": "undefined" },
  build: {
    outDir: fileURLToPath(new URL("../../docs/assets/widget-demo/", import.meta.url)),
    emptyOutDir: true,
    lib: {
      entry: fileURLToPath(new URL("./showcase.tsx", import.meta.url)),
      name: "ToolboxShowcase",
      formats: ["iife"],
      fileName: () => "showcase.js",
    },
  },
});
