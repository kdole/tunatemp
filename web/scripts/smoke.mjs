// Browser smoke test: serve the production build, load it in headless Chromium, and fail if the
// map or the data layer doesn't load, a tap doesn't show a reading, or anything errors.
// Run after `npm run build`:
//   npm run smoke                                 hermetic (CI)
//   npm run smoke -- --live --screenshot out.png  real base map + data.tunatemp.com, save a picture
//   add --scale 3 for phone-resolution screenshots (also saves out-close.png, the popup close button)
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
    scale: { type: "string", default: "1" }, // device pixel ratio for screenshots (e.g. 3 for a phone)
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
  // The same SST fixture for both windows (the app opens on 72 h; the 24 h radio switches).
  ...Object.fromEntries([24, 72].flatMap((w) => [
    [`sst_${w}h`, grid(`sst_${w}h`, SST, (x, y) => (x > 0.7 && y < 0.2 ? NaN : 12 + 6 * x + (x > 0.5 ? 1 : 0)))],
    [`sst_${w}h_age`, grid(`sst_${w}h_age`, { scale: 0.01, offset: 0, transform: null, units: "h" }, (x) => 2 + 20 * x)],
    [`sst_${w}h_source`, grid(`sst_${w}h_source`, { scale: 1, offset: 0, transform: null, units: "1", codes: { 1: "goes18", 2: "n20", 3: "n21" } }, (x) => (x < 0.5 ? 1 : 2))],
  ])),
  mur_bg: grid("mur_bg", { scale: 0.01, offset: 15, transform: null, units: "degC" }, (x) => 12 + 6 * x),
  chl_gapfilled: grid("chl_gapfilled", { scale: 0.001, offset: 0, transform: "log10", units: "mg m-3" }, (x) => 10 ** (-1 + 2 * x)),
  // Days since observed: the west 30 % was gap-filled, last seen 3 days before.
  chl_obs_age_d: grid("chl_obs_age_d", { scale: 1, offset: 0, transform: null, units: "1" }, (x) => (x < 0.3 ? 3 : 0)),
  // Latest PACE pass (ADR-033): clear over the east 60 %, cloud to the west.
  chl_pass: grid("chl_pass", { scale: 0.001, offset: 0, transform: "log10", units: "mg m-3" }, (x) => (x < 0.4 ? NaN : 10 ** (-0.8 + 2 * x))),
  // A 12 cm eddy high in the middle of the region.
  ssh_anom: grid("ssh_anom", { scale: 0.001, offset: 0, transform: null, units: "m" }, (x, y) =>
    0.12 * Math.exp(-((x - 0.5) ** 2 + (y - 0.5) ** 2) / 0.05) - 0.03),
};
// A front along the SST step at x = 0.5 (middle of the bbox).
const midLon = (b.lon_min + b.lon_max) / 2;
const vectors = {
  ...Object.fromEntries([24, 72].flatMap((w) => [
    [`fronts_${w}h`, {
      type: "FeatureCollection",
      properties: { window_h: w },
      features: [
        {
          type: "Feature",
          geometry: { type: "LineString", coordinates: [[midLon, b.lat_min + 0.2], [midLon, b.lat_max - 0.2]] },
          properties: { length_km: 440, grad_c_km: 0.3, dt_c: 1.0 },
        },
      ],
    }],
    [`isotherms_${w}h`, { type: "FeatureCollection", properties: { window_h: w }, features: [] }],
  ])),
  currents_hfr_25h: currentsFixture(),
  // Live readings for two of the static file's buoys (ADR-029); 46013 reports no water temp.
  buoys: {
    type: "FeatureCollection",
    properties: { max_age_h: 6 },
    features: [
      { type: "Feature", geometry: { type: "Point", coordinates: [-122.838, 37.75] },
        properties: { id: "46026", name: "San Francisco", owner: "NDBC", wtmp_c: 14.2, wtmp_t: "2026-12-03T13:40Z", wspd_m_s: 6, wdir_deg: 320, wind_t: "2026-12-03T13:40Z" } },
      { type: "Feature", geometry: { type: "Point", coordinates: [-123.317, 38.235] },
        properties: { id: "46013", name: "Bodega Bay", owner: "NDBC", wvht_m: 2.8, dpd_s: 16, wave_t: "2026-12-03T13:40Z" } },
    ],
  },
};
// HF radar arrows on a 0.06° grid over the whole bbox, flowing SSE at 0.3 m/s, with the
// pipeline's thinning levels (currents.thin_level).
function currentsFixture() {
  const features = [];
  for (let i = 0; b.lat_min + 0.06 * i <= b.lat_max; i++) {
    for (let j = 0; b.lon_min + 0.06 * j <= b.lon_max; j++) {
      const z = i % 4 === 0 && j % 4 === 0 ? 2 : i % 2 === 0 && j % 2 === 0 ? 1 : 0;
      features.push({
        type: "Feature",
        geometry: { type: "Point", coordinates: [b.lon_min + 0.06 * j, b.lat_min + 0.06 * i] },
        properties: { speed_m_s: 0.3, dir_deg: 160, z, hours: 25 },
      });
    }
  }
  return { type: "FeatureCollection", properties: { window_h: 25 }, features };
}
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
        ...Object.fromEntries([24, 72].flatMap((w) => [
          [`sst_${w}h`, layerEntry(`sst_${w}h`, {
            data_time: "2026-12-03T11:00:00Z", clear_frac: 0.7, range: [12, 19], window_h: w,
            scenes: { goes18: w, n20: 3 }, newest_source: "goes18", newest_clear_frac: 0.15,
          })],
          [`sst_${w}h_age`, layerEntry(`sst_${w}h_age`, {})],
          [`sst_${w}h_source`, layerEntry(`sst_${w}h_source`, {})],
          [`fronts_${w}h`, { status: "ok", geojson: `${prefix}fronts_${w}h.geojson`, features: 1 }],
          [`isotherms_${w}h`, { status: "ok", geojson: `${prefix}isotherms_${w}h.geojson`, features: 0 }],
        ])),
        mur_bg: layerEntry("mur_bg", { data_date: "2026-12-02" }),
        currents_hfr_25h: {
          status: "ok", geojson: `${prefix}currents_hfr_25h.geojson`, window_h: 25,
          data_time: "2026-12-03T09:00:00Z", features: vectors.currents_hfr_25h.features.length,
        },
        currents_hfr_1h: { status: "missing", group: "currents", error: "fixture: no latest hour" },
        buoys: { status: "ok", geojson: `${prefix}buoys.geojson`, features: 2, reporting: 2, max_age_h: 6, data_time: "2026-12-03T13:40Z" },
        chl_gapfilled: layerEntry("chl_gapfilled", { data_date: "2026-12-01", range: [0.1, 10] }),
        chl_obs_age_d: layerEntry("chl_obs_age_d", { data_date: "2026-12-01", filled_frac: 0.3, lookback_days: 7 }),
        chl_pass: layerEntry("chl_pass", {
          data_time: "2026-12-02T20:41:48Z", clear_frac: 0.6, range: [0.2, 12],
          newer_skipped: [{ time: "2026-12-03T20:36:48Z", clear_frac: 0.004, viewed_frac: 0.85 }],
        }),
        ssh_anom: layerEntry("ssh_anom", { data_date: "2026-12-03", range: [-0.03, 0.09], sla_regional_mean_m: 0.22 }),
      },
    },
  ],
};
function fixture(url) {
  const path = new URL(url).pathname.slice(1);
  if (path === "manifest.json") return { contentType: "application/json", body: JSON.stringify(manifest) };
  if (path === "latest.json") {
    return { contentType: "application/json", body: JSON.stringify({ ...manifest, runs: manifest.runs.slice(0, 1) }) };
  }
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
    deviceScaleFactor: Number(opts.scale),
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

  // Static layers (ADR-028): depth contours and landmarks load from the app's own files.
  {
    const counts = await page
      .waitForFunction(() => document.documentElement.dataset.landmarks, null, { timeout: TIMEOUT_MS })
      .then(() => page.evaluate(() => ({ ...document.documentElement.dataset })))
      .catch(() => null);
    if (!counts) problems.push("landmarks never loaded");
    else if (!(Number(counts.landmarks) > 10) || !(Number(counts.depth) > 3))
      problems.push(`landmarks ${counts.landmarks}, depth levels ${counts.depth}`);
    else console.log(`landmarks: ${counts.landmarks}; depth levels: ${counts.depth}`);
    // This run's buoy readings (ADR-029): buoys with a water temperature.
    const withTemp = await page
      .waitForFunction(() => document.documentElement.dataset.buoys, null, { timeout: TIMEOUT_MS })
      .then((h) => h.jsonValue())
      .catch(() => null);
    if (withTemp == null) problems.push("buoy readings never loaded");
    else if (!opts.live && withTemp !== "1") problems.push(`expected 1 buoy with a water temp, got ${withTemp}`);
    else console.log(`buoys with a water temp: ${withTemp}`);
    // Depths and isotherms are both dark lines: switching one on switches the other off.
    await page.locator("#ov-iso").check();
    const depthAfterIso = await page.locator("#ov-depth").isChecked();
    await page.locator("#ov-depth").check();
    const isoAfterDepth = await page.locator("#ov-iso").isChecked();
    if (depthAfterIso || isoAfterDepth) problems.push("depths and isotherms were on together");
    else console.log("depths/isotherms: exclusive");
  }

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
  if (opts.screenshot) {
    await page.screenshot({ path: opts.screenshot });
    const close = page.locator(".maplibregl-popup-close-button");
    if (await close.count()) await close.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-close.png") });
  }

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

  // The north-east of the region is land: the land layer covers the data there and a tap reads
  // "Land" instead of the values the pipeline extends under it (ADR-027).
  {
    await page.mouse.click(box.x + box.width * 0.75, box.y + box.height * 0.25);
    const r = await page.locator(".readout").textContent({ timeout: 10_000 }).catch(() => null);
    if (!/Land/.test(r ?? "") || /°F|Chl|Sea height/.test(r ?? "")) problems.push(`tap on land read: ${r}`);
    else console.log(`land tap readout: ${r}`);
  }

  // Measure (ADR-030): two taps give distance and course from the eastern end to the western end;
  // the button again turns it off and taps read values again.
  {
    await page.locator("#measure-btn").click();
    await page.mouse.click(box.x + box.width * 0.4, box.y + box.height * 0.5);
    await page.mouse.click(box.x + box.width * 0.7, box.y + box.height * 0.5);
    const m = await page.evaluate(() => document.documentElement.dataset.measure);
    const card = await page.locator("#measure").textContent();
    // Due west along the screen: course ~270 T (Mercator: a horizontal line is a rhumb line).
    if (!/^\d+(\.\d)? NM · 2(69|70|71)° T$/.test(m ?? "") || !/Back 09[01]° T/.test(card ?? ""))
      problems.push(`measure read: ${m} / ${card}`);
    else console.log(`measure: ${card}`);
    if (opts.screenshot) {
      await page.waitForTimeout(500); // the line's GeoJSON is parsed in a worker
      await page.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-measure.png") });
    }
    await page.locator("#measure-btn").click();
    if (await page.locator("#measure").isVisible()) problems.push("measure card still shown after turning it off");
  }

  // HF radar currents (25 h mean): arrows load, a tap reads the current in knots.
  await page.selectOption("#currents", "25h");
  const arrows = await page
    .waitForFunction(() => Number(document.documentElement.dataset.currents) > 0, null, { timeout: TIMEOUT_MS })
    .then(() => page.evaluate(() => document.documentElement.dataset.currents))
    .catch(() => null);
  if (!arrows) problems.push("current arrows never loaded");
  else {
    // The tap queries rendered arrows, which can take a few seconds to draw with CI's software
    // GL (a fixed 300 ms wait failed every CI run from 41a0eda on): tap again until it reads one.
    let r = null;
    for (let i = 0; i < 20; i++) {
      await page.waitForTimeout(500);
      await page.mouse.click(box.x + box.width * 0.55, box.y + box.height * 0.6);
      r = await page.locator(".readout").textContent({ timeout: 10_000 }).catch(() => null);
      if (opts.live || /Current /.test(r ?? "")) break;
    }
    if (!opts.live && !/Current 0\.6 kn toward SSE/.test(r ?? "")) problems.push(`no current in readout: ${r}`);
    else console.log(`current arrows: ${arrows}; tap readout: ${r}`);
    if (opts.screenshot) await page.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-currents.png") });
  }
  // The latest-hour layer is missing in the fixture: the status says so instead of failing.
  if (!opts.live) {
    await page.selectOption("#currents", "1h");
    await page.waitForTimeout(300);
    const st = await page.locator("#status").textContent();
    if (!/Currents not available/.test(st ?? "")) problems.push(`missing currents not reported: ${st}`);
    // Seen with Details closed, as it is for a new visitor; the reason is inside.
    const shown = { details: await page.locator("#status").isVisible(), notice: await page.locator("#notice").isVisible() };
    if (shown.details || !shown.notice) problems.push(`details should be closed and the notice shown: ${JSON.stringify(shown)}`);
    await page.locator("#details summary").click();
    if (!(await page.locator("#status").isVisible())) problems.push("Details didn't open");
    await page.locator("#details summary").click();
  }
  await page.selectOption("#currents", "off");
  if (!opts.live && (await page.locator("#notice").isVisible())) problems.push("notice shown with nothing missing");

  // SST status separates the composite's coverage from the newest scene's.
  {
    const st = await page.locator("#status").textContent();
    const want = opts.live ? /h composite: \d+% of the sea clear\. Newest scene/ : /72 h composite: 70% of the sea clear\. Newest scene .*\(GOES-18, 15% clear\)/;
    if (!want.test(st ?? "")) problems.push(`SST status wording: ${st}`);
  }

  // Map credits (ADR-031): Copernicus only while one of its layers is shown; no NOAA lines.
  const credits = () => page.evaluate(() => document.querySelector(".maplibregl-ctrl-attrib-inner")?.textContent ?? "");
  const sstCredits = await credits();
  if (/Copernicus|NOAA/.test(sstCredits) || (opts.live && !/OpenStreetMap/.test(sstCredits))) problems.push(`SST credits: ${sstCredits}`);

  // Switch to chlorophyll: still no errors.
  await page.locator('input[name="layer"][value="chl"]').check();
  await page.waitForTimeout(500);
  const chlCredits = await credits();
  if (!/Copernicus Marine Service/.test(chlCredits)) problems.push(`chl credits lack Copernicus: ${chlCredits}`);
  else console.log(`credits on chlorophyll: ${chlCredits}`);
  const status = await page.locator("#status").textContent();
  if (!/chlorophyll/i.test(status ?? "")) problems.push(`chl status missing: ${status}`);
  else if (!/Hatched = gap-filled/.test(status ?? "")) problems.push(`chl status doesn't explain the hatching: ${status}`);
  // The tap says whether the chlorophyll there was observed or filled.
  await page.mouse.click(box.x + box.width * 0.55, box.y + box.height * 0.6);
  const chlRead = await page.locator(".readout").textContent({ timeout: 10_000 }).catch(() => null);
  if (!/Chl [0-9.]+ mg\/m³ \(daily map, (observed|gap-filled)/.test(chlRead ?? "") || /PACE/.test(chlRead ?? "")) problems.push(`chl readout without observed/filled: ${chlRead}`);
  else console.log(`chl tap readout: ${chlRead}`);
  if (opts.screenshot) await page.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-chl.png") });
  // Fill gaps off → observed cells only.
  await page.locator("#ov-mur").uncheck();
  await page.waitForTimeout(300);
  const obsOnly = await page.locator("#status").textContent();
  if (!/Observed cells only/.test(obsOnly ?? "")) problems.push(`Fill gaps off on chl not reported: ${obsOnly}`);
  if (opts.screenshot) await page.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-chl-observed.png") });
  await page.locator("#ov-mur").check();

  // Latest pass: its own status (time, coverage, newer cloudy pass), no Copernicus credit,
  // Fill gaps greyed, and the tap reads the pass where it saw the water and "cloud" where not.
  await page.locator('input[name="chlmode"][value="pass"]').check();
  await page.waitForTimeout(500);
  const passStatus = (await page.locator("#status").textContent()) ?? "";
  if (opts.live && /Latest-pass chlorophyll not available/.test(passStatus)) {
    console.log(`latest pass: not in the live run yet (${passStatus})`);
  } else {
    if (!/Latest PACE satellite pass .*% of the sea clear\. Observed pixels only/.test(passStatus)) problems.push(`pass status: ${passStatus}`);
    else console.log(`pass status: ${passStatus}`);
    if (!opts.live && !/newer pass at .* was clouded over/.test(passStatus)) problems.push(`pass status lacks the cloudy newer pass: ${passStatus}`);
    const passCredits = await credits();
    if (/Copernicus/.test(passCredits)) problems.push(`Copernicus credit on the PACE pass: ${passCredits}`);
    const fillOff = await page.locator("#ov-mur").evaluate((e) => e.parentElement.classList.contains("unavailable"));
    if (!fillOff) problems.push("Fill gaps not greyed on the latest pass");
    if (!opts.live) {
      await page.mouse.click(box.x + box.width * 0.7, box.y + box.height * 0.6);
      const passRead = await page.locator(".readout").textContent({ timeout: 10_000 }).catch(() => null);
      if (!/Chl [0-9.]+ mg\/m³ \(PACE pass Dec /.test(passRead ?? "") || /daily map/.test(passRead ?? "")) problems.push(`pass tap: ${passRead}`);
      else console.log(`pass tap readout: ${passRead}`);
      await page.mouse.click(box.x + box.width * 0.3, box.y + box.height * 0.85); // fixture cloud, clear of the panel
      await page.waitForTimeout(500);
      const cloudRead = await page.locator(".readout").textContent({ timeout: 10_000 }).catch(() => null);
      if (!/Chl: cloud here in the Dec .* pass/.test(cloudRead ?? "") || /daily map/.test(cloudRead ?? "")) problems.push(`pass tap in cloud: ${cloudRead}`);
    }
    if (opts.screenshot) await page.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-chl-pass.png") });
  }
  await page.locator('input[name="chlmode"][value="daily"]').check();
  await page.waitForTimeout(300);

  // Sea height: symmetric fitted range, status names the day, the tap reads it in cm.
  await page.locator('input[name="layer"][value="ssh"]').check();
  await page.waitForTimeout(500);
  const sshStatus = await page.locator("#status").textContent();
  if (!/Sea height for/.test(sshStatus ?? "")) problems.push(`ssh status missing: ${sshStatus}`);
  const sshScale = await scale();
  if (!opts.live && (sshScale.min !== "-9" || sshScale.max !== "9")) problems.push(`ssh fit range ${JSON.stringify(sshScale)}, expected ±9`);
  await page.mouse.click(box.x + box.width * 0.55, box.y + box.height * 0.6);
  const sshRead = await page.locator(".readout").textContent({ timeout: 10_000 }).catch(() => null);
  if (!/Sea height [+−0-9]+ cm/.test(sshRead ?? "")) problems.push(`no sea height in readout: ${sshRead}`);
  else console.log(`sea height: fit ${sshScale.min}…${sshScale.max} cm; tap readout: ${sshRead}`);
  if (opts.screenshot) await page.screenshot({ path: opts.screenshot.replace(/(\.png)?$/, "-ssh.png") });

  // Live refresh (ADR-035): a newer run appears while the page is open. The view, layer and open
  // readout stay; the new run's files load. Then, on an older run the user picked, it stays put.
  if (!opts.live) {
    const original = manifest.runs;
    const runAt = (t) => {
      const p = `runs/${t}/${t.replace(/[-:]/g, "").replace("Z", "0000Z")}/`;
      return JSON.parse(JSON.stringify(original[0]).replaceAll(prefix, p).replaceAll(original[0].t, t));
    };
    const requested = [];
    const onRequest = (r) => requested.push(r.url());
    page.on("request", onRequest);
    await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.5);
    await page.mouse.wheel(0, -400);
    await page.waitForTimeout(800);
    await page.mouse.click(box.x + box.width * 0.55, box.y + box.height * 0.6);
    await page.locator(".readout").waitFor({ timeout: 10_000 }).catch(() => problems.push("refresh: no readout before"));
    const popupAt = () => page.evaluate(() => document.querySelector(".maplibregl-popup")?.getAttribute("style") ?? null);
    const before = await popupAt();

    manifest.runs = [runAt("2026-12-03T15Z"), ...original];
    manifest.generated = new Date().toISOString();
    await page.evaluate(() => window.tunatempRefresh());
    const sel = await page.evaluate(() => {
      const r = document.getElementById("run");
      return { value: r.value, n: r.options.length, text: r.selectedOptions[0]?.textContent ?? "" };
    });
    if (sel.value !== "0" || sel.n !== 2 || !sel.text.includes("(latest)")) problems.push(`refresh: run list ${JSON.stringify(sel)}`);
    if (!requested.some((u) => u.includes("/runs/2026-12-03T15Z/"))) problems.push("refresh: new run's files not loaded");
    if (!(await page.locator('input[name="layer"][value="ssh"]').isChecked())) problems.push("refresh: layer changed");
    if (!(await page.locator("#run-box").evaluate((e) => e.classList.contains("updated")))) problems.push("refresh: no update highlight");
    const after = await popupAt();
    if (!after) problems.push("refresh: readout closed");
    else if (after !== before) problems.push(`refresh: view moved (popup ${before} → ${after})`);

    await page.locator("#run").selectOption("1"); // the 14Z run, on purpose
    await page.waitForTimeout(300);
    manifest.runs = [runAt("2026-12-03T16Z"), ...manifest.runs];
    manifest.generated = new Date(Date.now() + 1000).toISOString();
    await page.evaluate(() => window.tunatempRefresh());
    const kept = await page.evaluate(() => document.getElementById("run").value);
    const keptStatus = (await page.locator("#status").textContent()) ?? "";
    if (kept !== "2" || !keptStatus.includes("(newest:")) problems.push(`refresh: older run not kept (index ${kept}; ${keptStatus})`);
    else console.log(`live refresh: followed the new run; kept the picked older run (${keptStatus.split(" · ")[0]})`);
    page.off("request", onRequest);

    // A fresh page opens on latest.json (newest run only), then fills in the full run list (ADR-037).
    const fresh = await browser.newPage();
    const freshReqs = [];
    fresh.on("request", (r) => freshReqs.push(new URL(r.url()).pathname));
    await fresh.route(
      (url) => url.origin !== origin,
      (route) => {
        const f = route.request().url().startsWith(DATA_ORIGIN) ? fixture(route.request().url()) : null;
        if (f) return route.fulfill(f);
        if (route.request().url().includes("/styles/")) {
          return route.fulfill({ contentType: "application/json", body: JSON.stringify(STUB_STYLE) });
        }
        return route.abort("blockedbyclient");
      },
    );
    await fresh.goto(base);
    const listed = await fresh
      .waitForFunction(() => document.getElementById("run").options.length === 3, null, { timeout: TIMEOUT_MS })
      .then(() => true)
      .catch(() => false);
    const li = freshReqs.indexOf("/latest.json");
    const mi = freshReqs.indexOf("/manifest.json");
    const firstGrid = freshReqs.findIndex((u) => u.endsWith(".grid.bin"));
    if (!listed) problems.push("latest.json: the full run list never replaced the newest run");
    else if (li < 0 || mi < li || firstGrid < li || mi < firstGrid) {
      problems.push(`latest.json: request order ${JSON.stringify(freshReqs.filter((u) => u.endsWith("json")).slice(0, 6))}`);
    } else console.log("latest.json: opened on the newest run, then listed all 3 runs");
    await fresh.close();
    manifest.runs = original;
  }

  // Chlorophyll tapped before the app's script has run: its options must show once it does.
  const early = await browser.newPage();
  let release;
  const gate = new Promise((r) => (release = r));
  await early.route((url) => url.origin !== origin, (route) => route.abort("blockedbyclient"));
  await early.route(/\/assets\/.*\.js$/, async (route) => {
    await gate;
    await route.continue();
  });
  await early.goto(base, { waitUntil: "commit" });
  await early.locator('input[name="layer"][value="chl"]').check({ timeout: TIMEOUT_MS });
  release();
  await early.waitForFunction(() => document.getElementById("window").classList.contains("hidden"), null, { timeout: TIMEOUT_MS })
    .catch(() => problems.push("early Chlorophyll tap: Temp options still shown"));
  if (await early.locator("#chlmode").evaluate((e) => e.classList.contains("hidden"))) {
    problems.push("early Chlorophyll tap: Chlorophyll options hidden");
  }
  await early.close();

  // Untrusted data: the public site ignores ?data=, markup in the data shows as text (ADR-039), and
  // the page's policy blocks inline script and other hosts (ADR-040).
  if (!opts.live) {
    const OTHER = "https://other.example/";
    const MARKUP = "<img src=x onerror=window.__injected=1>";
    const cors = { "access-control-allow-origin": "*" };
    const open = async (url) => {
      const p = await browser.newPage({ viewport: { width: 800, height: 600 } });
      const toOther = [];
      await p.route(
        (u) => u.origin !== origin,
        (route) => {
          const u = new URL(route.request().url());
          if (u.hostname === "tunatemp.com") {
            // The built site, under its public hostname.
            return route.fulfill({ path: `dist${u.pathname === "/" ? "/index.html" : u.pathname}` });
          }
          if (u.href.startsWith(OTHER)) toOther.push(u.href);
          if (u.href.startsWith(OTHER) || u.origin === DATA_ORIGIN) {
            const f = fixture(u.href);
            return f ? route.fulfill({ ...f, headers: cors }) : route.fulfill({ status: 404, headers: cors, body: "" });
          }
          if (u.pathname.startsWith("/styles/")) {
            return route.fulfill({ contentType: "application/json", headers: cors, body: JSON.stringify(STUB_STYLE) });
          }
          return route.abort("blockedbyclient");
        },
      );
      await p.goto(url);
      await p
        .waitForFunction(() => document.documentElement.dataset.dataState === "loaded", null, { timeout: TIMEOUT_MS })
        .catch(() => problems.push(`${url}: data never loaded`));
      return { p, toOther };
    };

    const pub = await open(`https://tunatemp.com/?data=${OTHER}`);
    if (pub.toOther.length) problems.push(`public site used ?data=: ${pub.toOther[0]}`);
    else console.log("?data= on the public site: ignored");
    const blocked = await pub.p.evaluate(async (other) => {
      const img = document.createElement("div");
      img.innerHTML = "<img src=data:, onerror=window.__injected=1>";
      document.body.append(img);
      const s = document.createElement("script");
      s.textContent = "window.__injected=1";
      document.body.append(s);
      const reached = await fetch(other).then(() => true, () => false);
      await new Promise((r) => setTimeout(r, 300));
      return !window.__injected && !reached;
    }, OTHER);
    if (!blocked || pub.toOther.length) problems.push("the page's Content-Security-Policy didn't block injected script or another host");
    else console.log("policy: injected script and other hosts blocked");
    await pub.p.close();

    const header = files.sst_72h_source.header;
    const codes = header.codes;
    header.codes = { 1: MARKUP, 2: MARKUP, 3: MARKUP };
    const local = await open(base);
    await local.p.mouse.click(440, 360);
    const text = await local.p.locator(".readout").textContent({ timeout: 10_000 }).catch(() => null);
    await local.p.waitForTimeout(300);
    const ran = await local.p.evaluate(() => !!window.__injected || !!document.querySelector(".readout img"));
    if (ran || !text?.includes(MARKUP)) problems.push(`markup in the data wasn't shown as text: ${text}`);
    else console.log("markup in the data: shown as text");
    await local.p.close();
    header.codes = codes;
  }
} finally {
  await browser.close();
  await new Promise((resolve) => server.httpServer.close(resolve));
}

if (problems.length) {
  console.error("Smoke test FAILED:\n  " + problems.join("\n  "));
  process.exit(1);
}
console.log("Smoke test passed: map and data loaded, tap reading shown, no errors.");
