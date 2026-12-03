// Browser smoke test: serve the production build, load it in headless Chromium, and fail if the
// map doesn't load or anything errors. Run after `npm run build`:  npm run smoke
//
// Hermetic on purpose: the third-party base map is replaced with a tiny local style and all other
// external requests are blocked, so CI never fails because a tile server is slow or down.
import { chromium } from "playwright";
import { preview } from "vite";

const TIMEOUT_MS = 30_000;
const STUB_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#c0c4c8" } }],
};

const server = await preview({ preview: { port: 4174, strictPort: true }, logLevel: "warn" });
const base = server.resolvedUrls.local[0];
const origin = new URL(base).origin;

const problems = [];
const browser = await chromium.launch({
  // CI sets SMOKE_BROWSER_CHANNEL=chrome to use the runner's preinstalled Google Chrome
  // (no browser download). Locally: `npx playwright install chromium --only-shell` once.
  channel: process.env.SMOKE_BROWSER_CHANNEL || undefined,
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"], // software WebGL
});
try {
  const page = await browser.newPage({ viewport: { width: 800, height: 600 } });
  page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(`console error: ${m.text()}`);
  });
  page.on("response", (r) => {
    if (r.url().startsWith(origin) && r.status() >= 400) {
      problems.push(`HTTP ${r.status()} ${r.url()}`);
    }
  });

  await page.route(
    (url) => url.origin !== origin,
    (route) => {
      const url = route.request().url();
      if (url.includes("/styles/")) {
        return route.fulfill({ contentType: "application/json", body: JSON.stringify(STUB_STYLE) });
      }
      return route.abort("blockedbyclient");
    },
  );

  await page.goto(base);
  await page
    .waitForFunction(() => document.documentElement.dataset.mapState !== "loading", null, {
      timeout: TIMEOUT_MS,
    })
    .catch(() => problems.push(`map did not finish loading within ${TIMEOUT_MS / 1000}s`));

  const state = await page.evaluate(() => document.documentElement.dataset.mapState);
  if (state !== "loaded") problems.push(`map state is "${state}", expected "loaded"`);
  const canvas = await page.evaluate(() => {
    const c = document.querySelector("canvas.maplibregl-canvas");
    return c ? { w: c.width, h: c.height } : null;
  });
  if (!canvas || canvas.w === 0 || canvas.h === 0) problems.push("no map canvas");
} finally {
  await browser.close();
  await new Promise((resolve) => server.httpServer.close(resolve));
}

if (problems.length) {
  console.error("Smoke test FAILED:\n  " + problems.join("\n  "));
  process.exit(1);
}
console.log("Smoke test passed: map loaded with no errors.");
