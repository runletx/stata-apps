import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { viteSingleFile } from "vite-plugin-singlefile";

// One self-contained HTML file (scripts and styles inlined): served by the Python package as
// ui://stata-apps/event-study.html (MCP Apps) and by the companion browser server, so end users
// never need Node.
//
// Size: the panel only uses function components + hooks, so React is aliased to preact/compat at build
// time (react-dom alone was ~218 KB of the ~990 KB bundle). The source still imports "react"; type
// checking is unchanged.
export default defineConfig(({ mode }) => ({
  plugins: [react(), viteSingleFile()],
  resolve: {
    alias: [
      { find: /^react-dom\/client$/, replacement: "preact/compat/client" },
      { find: /^react-dom$/, replacement: "preact/compat" },
      { find: /^react\/jsx-runtime$/, replacement: "preact/jsx-runtime" },
      { find: /^react\/jsx-dev-runtime$/, replacement: "preact/jsx-dev-runtime" },
      { find: /^react$/, replacement: "preact/compat" },
    ],
  },
  // Two single-file panels, one build each (the single-file plugin inlines one entry per build):
  //   vite build              -> dist/event_study.html (Event Study Lab)
  //   vite build --mode kit   -> dist/chart.html       (Kit panel: Table Kit now, Chart Kit next)
  build: {
    outDir: "dist",
    emptyOutDir: mode !== "kit",
    rollupOptions: { input: mode === "kit" ? "chart.html" : "event_study.html" },
  },
  test: { include: ["src/**/*.test.ts"], environment: "node" },
}));
