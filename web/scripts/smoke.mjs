// Browser smoke test: serve the production build, load it in headless Chromium, and fail if the
// map or the data layer doesn't load, a tap doesn't show a reading, or anything errors.
// Run after `npm run build`:
//   npm run smoke                                 hermetic (CI)
//   npm run smoke -- --live --screenshot out.png  real base map + data.tunatemp.com, save a picture
//
// Hermetic mode replaces the third-party base map with a tiny local style, serves a synthetic
// manifest + value grids for data.tunatemp.com, and blocks every other external request, so CI
// never fails because a tile server or the pipeline is down.
import { readFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { chromium } from "playwright";
import { preview } from "vite";
import { parse } from "yaml";

const { values: opts } = parseArgs({
  options: {
    live: { type: "boolean", default: false },
    screenshot: { type: "string" },
    width: { type: "string", default: "800" },
    height: { type: "string", default: "600" },
  },
});
const TIMEOUT_MS = opts.live ? 60_000 : 30_000;
const DATA_ORIGIN = "https://data.tunatemp.com";
const STUB_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#c0c4c8" } }],
};

// --- Synthetic data in the pipeline's formats (docs/ARCHITECTURE.md) ---------------------------
const region = parse(readFileSync(new URL("../../pipeline/config.yaml", import.meta.url), "utf8")).region;
const b = region.bbox;
const W = 97;
const H = 83;
function grid(layer, enc, f) {
  const raw = Buffer.alloc(W * H * 2);
  for (let r = 0; r < H; r++) {
    for (let c = 0; c < W; c++) {
      const v = f(c / (W - 1), r / (H - 1));
      let q = -32768;
      if (Number.isFinite(v)) {
        const s = enc.transform === "log10" ? Math.log10(v) : v;
        q = Math.max(-32767, Math.min(32767, Math.round((s - enc.offset) / enc.scale)));
      }
      raw.writeInt16LE(q, 2 * (r * W + c));
    }
  }
  const header = {
    format: "tunatemp-valuegrid", version: 1, width: W, height: H, dtype: "int16",
    byte_order: "little", row_order: "north-to-south", rows: "web-mercator",
    bbox: [b.lon_min, b.lat_min, b.lon_max, b.lat_max], nodata: -32768, layer, ...enc,
  };
  return { raw, header };
}
const SST = { scale: 0.001, offset: 15, transform: null, units: "degC" };
const prefix = "runs/2026-12-03T14Z/20261203T142550Z/";
const files = {
  sst_24h: grid("sst_24h", SST, (x, y) => (x > 0.7 && y < 0.2 ? NaN : 12 + 6 * x + (x > 0.5 ? 1 : 0))),
  sst_24h_age: grid("sst_24h_age", { scale: 0.01, offset: 0, transform: null, units: "h" }, (x) => 2 + 20 * x),
  sst_24h_source: grid("sst_24h_source", { scale: 1, offset: 0, transform: null, units: "1", codes: { 1: "goes18", 2: "n20", 3: "n21" } }, (x) => (x < 0.5 ? 1 : 2)),
  mur_bg: grid("mur_bg", { scale: 0.01, offset: 15, transform: null, units: "degC" }, (x) => 12 + 6 * x),
  chl_gapfilled: grid("chl_gapfilled", { scale: 0.001, offset: 0, transform: "log10", units: "mg m-3" }, (x) => 10 ** (-1 + 2 * x)),
  chl_interp: grid("chl_interp", { scale: 1, offset: 0, transform: null, units: "1" }, (x) => (x < 0.3 ? 1 : 0)),
};
// A front along the SST step at x = 0.5 (middle of the bbox).
const midLon = (b.lon_min + b.lon_max) / 2;
const vectors = {
  fronts_24h: {
    type: "FeatureCollection",
    properties: { window_h: 24 },
    features: [
      {
        type: "Feature",
        geometry: { type: "LineString", coordinates: [[midLon, b.lat_min + 0.2], [midLon, b.lat_max - 0.2]] },
        properties: { length_km: 440, grad_c_km: 0.3, dt_c: 1.0 },
      },
    ],
  },
  isotherms_24h: { type: "FeatureCollection", properties: { window_h: 24 }, features: [] },
};
const layerEntry = (name, extra) => ({
  status: "ok", grid: `${prefix}${name}.grid.bin`, header: `${prefix}${name}.grid.json`, ...extra,
});
const manifest = {
  schema: 1,
  generated: new Date().toISOString(),
  region: { name: region.name, bbox: [b.lon_min, b.lat_min, b.lon_max, b.lat_max] },
  latest: "2026-12-03T14Z",
  runs: [
    {
      t: "2026-12-03T14Z", published: "2026-12-03T14:25:50Z", prefix,
      layers: {
        sst_24h: layerEntry("sst_24h", {
          data_time: "2026-12-03T11:00:00Z", clear_frac: 0.7, range: [12, 19], window_h: 24,
          scenes: { goes18: 24, n20: 3 },
        }),
        sst_24h_age: layerEntry("sst_24h_age", {}),
        sst_24h_source: layerEntry("sst_24h_source", {}),
        mur_bg: layerEntry("mur_bg", { data_date: "2026-12-02" }),
        fronts_24h: { status: "ok", geojson: `${prefix}fronts_24h.geojson`, features: 1 },
        isotherms_24h: { status: "ok", geojson: `${prefix}isotherms_24h.geojson`, features: 0 },
        chl_gapfilled: layerEntry("chl_gapfilled", { data_date: "2026-12-01", range: [0.1, 10] }),
        chl_interp: layerEntry("chl_interp", { filled_frac: 0.3 }),
      },
    },
  ],
};
function fixture(url) {
  const path = new URL(url).pathname.slice(1);
  if (path === "manifest.json") return { contentType: "application/json", body: JSON.stringify(manifest) };
  const v = /([a-z0-9_]+)\.geojson$/.exec(path);
  if (v && vectors[v[1]]) return { contentType: "application/geo+json", body: JSON.stringify(vectors[v[1]]) };
  const m = /([a-z0-9_]+)\.grid\.(bin|json)$/.exec(path);
  if (!m || !files[m[1]]) return null;
  return m[2] === "bin"
    ? { contentType: "application/octet-stream", body: files[m[1]].raw }
    : { contentType: "application/json", body: JSON.stringify(files[m[1]].header) };
}

// --- Browser ------------------------------------------------------------------------------------
// --live fetches real data, so it must use an origin the bucket's CORS allows (localhost:4173).
const port = opts.live ? 4173 : 4174;
const server = await preview({ preview: { port, strictPort: true }, logLevel: "warn" });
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
  const page = await browser.newPage({
    viewport: { width: Number(opts.width), height: Number(opts.height) },
  });
  page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(`console error: ${m.text()}`);
  });
  page.on("response", (r) => {
    if ((r.url().startsWith(origin) || r.url().startsWith(DATA_ORIGIN)) && r.status() >= 400) {
      problems.push(`HTTP ${r.status()} ${r.url()}`);
    }
  });

  if (!opts.live) {
    await page.route(
      (url) => url.origin !== origin,
      (route) => {
        const url = route.request().url();
        if (url.startsWith(DATA_ORIGIN)) {
          const f = fixture(url);
          return f ? route.fulfill(f) : route.fulfill({ status: 404, body: "not in fixture" });
        }
        if (url.includes("/styles/")) {
          return route.fulfill({ contentType: "application/json", body: JSON.stringify(STUB_STYLE) });
        }
        return route.abort("blockedbyclient");
      },
    );
  }

  await page.goto(base);
  const waitFor = (attr, what) =>
    page
      .waitForFunction((a) => document.documentElement.dataset[a] !== "loading", attr, { timeout: TIMEOUT_MS })
      .catch(() => problems.push(`${what} did not finish loading within ${TIMEOUT_MS / 1000}s`));
  await waitFor("mapState", "map");
  await waitFor("dataState", "data layer");

  const states = await page.evaluate(() => ({ ...document.documentElement.dataset }));
  if (states.mapState !== "loaded") problems.push(`map state is "${states.mapState}", expected "loaded"`);
  if (states.dataState !== "loaded") problems.push(`data state is "${states.dataState}", expected "loaded"`);
  const canvas = await page.evaluate(() => {
    const c = document.querySelector("canvas.maplibregl-canvas");
    return c ? { w: c.width, h: c.height } : null;
  });
  if (!canvas || canvas.w === 0 || canvas.h === 0) problems.push("no map canvas");
  const fronts = await page
    .waitForFunction(() => document.documentElement.dataset.fronts, null, { timeout: TIMEOUT_MS })
    .then((h) => h.jsonValue())
    .catch(() => null);
  if (fronts == null) problems.push("fronts overlay never loaded");
  else if (!opts.live && fronts !== "1") problems.push(`expected 1 front line drawn, got ${fronts}`);
  else console.log(`front lines drawn: ${fronts}`);

  // Tap the middle of the map (inside the region) → a popup with a °F reading.
  const box = await page.locator("#map").boundingBox();
  await page.mouse.click(box.x + box.width * 0.55, box.y + box.height * 0.6);
  const readout = await page
    .locator(".readout")
    .textContent({ timeout: 10_000 })
    .catch(() => null);
  if (!readout) problems.push("tap showed no readout");
  // Live data can be cloudy at the tap point; a "no clear view" readout is still a working readout.
  else if (!/°F/.test(readout) && !(opts.live && /no clear view/.test(readout)))
    problems.push(`readout has no °F reading: ${readout}`);
  else if (!opts.live && !/by NOAA-20/.test(readout)) problems.push(`readout doesn't name the sensor: ${readout}`);
  else console.log(`tap readout: ${readout}`);
  if (opts.screenshot) await page.screenshot({ path: opts.screenshot });

  // Colour range (ADR-018): Fit is the SST default; Reset switches to the fixed range; Fit back.
  const scale = () =>
    page.evaluate(() => ({
      min: document.querySelector("#min").value,
      max: document.querySelector("#max").value,
      fit: document.querySelector("#fit").classList.contains("on"),
    }));
  const fitted = await scale();
  if (!fitted.fit) problems.push("Fit is not on by default");
  await page.locator("#reset").click();
  const fixed = await scale();
  if (fixed.fit || fixed.min !== "48" || fixed.max !== "70") problems.push(`Reset gave ${JSON.stringify(fixed)}`);
  await page.locator("#fit").click();
  const refit = await scale();
  if (!refit.fit || refit.min !== fitted.min || refit.max !== fitted.max)
    problems.push(`Fit gave ${JSON.stringify(refit)}, expected ${JSON.stringify(fitted)}`);
  else console.log(`colour range: fit ${fitted.min}–${fitted.max}, reset 48–70, fit again ok`);

  // Switch to chlorophyll: still no errors.
  await page.locator('input[name="layer"][value="chl"]').check();
  await page.waitForTimeout(500);
  const status = await page.locator("#status").textContent();
  if (!/chlorophyll/i.test(status ?? "")) problems.push(`chl status missing: ${status}`);
  if (opts.screenshot) await page.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-chl.png") });
} finally {
  await browser.close();
  await new Promise((resolve) => server.httpServer.close(resolve));
}

if (problems.length) {
  console.error("Smoke test FAILED:\n  " + problems.join("\n  "));
  process.exit(1);
}
console.log("Smoke test passed: map and data loaded, tap reading shown, no errors.");
