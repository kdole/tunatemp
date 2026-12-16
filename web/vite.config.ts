import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";
import { defineConfig, type Plugin } from "vite";

// The region comes from pipeline/config.yaml (never hard-code bboxes). Once the pipeline
// publishes manifest.json, the app will read the region from there instead.
const configPath = fileURLToPath(new URL("../pipeline/config.yaml", import.meta.url));
const config = parse(readFileSync(configPath, "utf8"));

/**
 * Content-Security-Policy for the built page (ADR-040), as a <meta> tag because GitHub Pages can't
 * send headers. Scripts: our own files plus index.html's inline one, by hash. Network: our data and
 * the base map. A new external host must be added here, or the browser blocks it. Not used by
 * `npm run dev` (Vite injects inline scripts), so `?data=` with a local folder needs the dev server.
 */
function csp(): Plugin {
  return {
    name: "tunatemp-csp",
    apply: "build",
    transformIndexHtml: {
      order: "post",
      handler(html) {
        const inline = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
          (m) => `'sha256-${createHash("sha256").update(m[1]).digest("base64")}'`,
        );
        const policy = [
          "default-src 'none'",
          `script-src 'self' ${inline.join(" ")}`,
          "worker-src 'self'",
          "style-src 'self'",
          "img-src 'self' data: blob:",
          "connect-src 'self' data: https://data.tunatemp.com https://tiles.openfreemap.org",
          "base-uri 'none'",
          "form-action 'none'",
        ].join("; ");
        return html.replace(
          '<meta charset="UTF-8" />',
          `<meta charset="UTF-8" />\n    <meta http-equiv="Content-Security-Policy" content="${policy}" />`,
        );
      },
    },
  };
}

export default defineConfig({
  plugins: [csp()],
  build: {
    chunkSizeWarningLimit: 1200, // maplibre-gl alone is ~800 kB minified
  },
  define: {
    __REGION__: JSON.stringify(config.region),
    __DISPLAY__: JSON.stringify(config.display),
  },
});
