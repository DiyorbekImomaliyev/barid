/// <reference types="vitest/config" />
import { readFileSync } from "node:fs";
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

import { devWithoutPolicy, offlineShell } from "./src/offline/build.ts";

const pkg = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as {
  dependencies: Record<string, string>;
};

// A relative base serves the same build from a GitHub Pages project path, a custom domain
// or `vite preview`; routes live in the URL hash, so no server rewrites are needed.
export default defineConfig({
  base: process.env.BARID_BASE ?? "./",
  // offlineShell: the service worker, built as sw.js with the list of files the app needs offline;
  // devWithoutPolicy: the dev server leaves out index.html's content security policy.
  plugins: [react(), tailwindcss(), offlineShell(), devWithoutPolicy()],
  define: { __RELATE_WASM_VERSION__: JSON.stringify(pkg.dependencies["@relate/relate-wasm"]) },
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  worker: { format: "es" },
  build: {
    target: "es2023",
    // The Relate engine is one 7 MB .wasm asset (2.5 MB gzipped); it is fetched by the
    // worker, never inlined into a chunk.
    assetsInlineLimit: (file) => (file.endsWith(".wasm") ? false : undefined),
    chunkSizeWarningLimit: 700,
    rolldownOptions: {
      output: {
        // Named vendor chunks: React and the UI kit load with the first screen; three.js and the charts load only
        // with the views that draw them.
        codeSplitting: {
          groups: [
            { name: "react", test: /[\\/]node_modules[\\/](react|react-dom|react-router|scheduler|cookie|set-cookie-parser)[\\/]/ },
            { name: "ui", test: /[\\/]node_modules[\\/](radix-ui|@radix-ui|@floating-ui|lucide-react|clsx|tailwind-merge)[\\/]/ },
            { name: "three", test: /[\\/]node_modules[\\/]three[\\/]/ },
            { name: "plot", test: /[\\/]node_modules[\\/](@observablehq|d3-[\w-]+|internmap|interval-tree-1d|isoformat|binary-search-bounds)[\\/]/ },
          ],
        },
      },
    },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
    testTimeout: 30_000,
    // A suite that reads the store loads the whole graph into the engine in its setup.
    hookTimeout: 60_000,
  },
});
