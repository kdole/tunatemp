import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";
import { defineConfig } from "vite";

// The region comes from pipeline/config.yaml (never hard-code bboxes). Once the pipeline
// publishes manifest.json, the app will read the region from there instead.
const configPath = fileURLToPath(new URL("../pipeline/config.yaml", import.meta.url));
const config = parse(readFileSync(configPath, "utf8"));

export default defineConfig({
  build: {
    chunkSizeWarningLimit: 1200, // maplibre-gl alone is ~800 kB minified
  },
  define: {
    __REGION__: JSON.stringify(config.region),
    __DISPLAY__: JSON.stringify(config.display),
  },
});
