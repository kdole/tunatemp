import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// MapLibre v6 loads its worker from a separate file. Vite won't bundle it unless we
// import it explicitly as an asset URL; without this the map stays blank.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "./style.css";
import { buildLut, colorize, turbo, viridis, type Ramp, type Scale } from "./lib/colormap";
import { cToF, formatAgo, formatChl, formatLatLon, formatTime, parseRunLabel } from "./lib/format";
import { fetchManifest, okLayer, type Manifest, type Run } from "./lib/manifest";
import { fetchGrid, valueAt, type ValueGrid } from "./lib/valuegrid";

maplibregl.setWorkerUrl(workerUrl);

const { bbox, home_port } = __REGION__;
// `?data=<url>` points the app at another copy of the bucket (e.g. a local `tunatemp run --out`).
const DATA_BASE =
  new URLSearchParams(location.search).get("data") ??
  (import.meta.env.VITE_DATA_BASE as string | undefined) ??
  "https://data.tunatemp.com/";
const STALE_MS = 12 * 3600_000;
// Free vector base map, no key (ADR-015).
const BASE_STYLE = "https://tiles.openfreemap.org/styles/positron";

type LayerKey = "sst" | "chl";

interface LayerDef {
  grid: string; // layer name in the manifest
  units: string;
  ramp: Ramp;
  log: boolean;
  toDisplay: (v: number) => number; // stored units → display units
  defaultRange: [number, number];
  fit: (lo: number, hi: number) => [number, number]; // round a fitted range (display units)
}

const LAYERS: Record<LayerKey, LayerDef> = {
  sst: {
    grid: "sst_24h",
    units: "°F",
    ramp: turbo,
    log: false,
    toDisplay: cToF,
    defaultRange: __DISPLAY__.sst_range_f,
    fit: (lo, hi) => [Math.floor(lo * 2) / 2, Math.ceil(hi * 2) / 2],
  },
  chl: {
    grid: "chl_gapfilled",
    units: "mg/m³",
    ramp: viridis,
    log: true,
    toDisplay: (v) => v,
    defaultRange: __DISPLAY__.chl_range_mg_m3,
    fit: (lo, hi) => [Number(lo.toPrecision(2)), Number(hi.toPrecision(2))],
  },
};

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const el = {
  panel: $("panel"),
  collapse: $<HTMLButtonElement>("collapse"),
  run: $<HTMLSelectElement>("run"),
  older: $<HTMLButtonElement>("older"),
  newer: $<HTMLButtonElement>("newer"),
  legend: $("legend"),
  legendBar: $<HTMLCanvasElement>("legend-bar"),
  min: $<HTMLInputElement>("min"),
  max: $<HTMLInputElement>("max"),
  units: $("units"),
  fit: $<HTMLButtonElement>("fit"),
  reset: $<HTMLButtonElement>("reset"),
  status: $("status"),
  banner: $("banner"),
};

const state = {
  manifest: null as Manifest | null,
  runIndex: 0,
  layer: "sst" as LayerKey | "none",
  scales: {} as Record<LayerKey, Scale>,
  current: null as ValueGrid | null, // grid shown on the map
  token: 0, // guards against out-of-order loads
};

for (const key of Object.keys(LAYERS) as LayerKey[]) {
  const d = LAYERS[key];
  const saved = localStorage.getItem(`scale.${key}`);
  const [min, max] = saved ? (JSON.parse(saved) as [number, number]) : d.defaultRange;
  state.scales[key] = { min, max, log: d.log };
}

// --- Map ---------------------------------------------------------------------------------------

const map = new maplibregl.Map({
  container: "map",
  style: BASE_STYLE,
  bounds: [
    [bbox.lon_min, bbox.lat_min],
    [bbox.lon_max, bbox.lat_max],
  ],
  fitBoundsOptions: { padding: 20 },
  attributionControl: { compact: true },
});
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
// maxZoom: show where you are among the fishing grounds, not the street you're on.
map.addControl(
  new maplibregl.GeolocateControl({ trackUserLocation: true, fitBoundsOptions: { maxZoom: 9 } }),
  "top-right",
);
map.addControl(new maplibregl.ScaleControl({ unit: "nautical" }), "bottom-left");

// State for the browser smoke test (scripts/smoke.mjs) and debugging:
// <html data-map-state="loading|loaded|error" data-data-state="loading|loaded|error">.
const root = document.documentElement;
root.dataset.mapState = "loading";
root.dataset.dataState = "loading";
map.on("error", (e) => {
  root.dataset.mapState = "error";
  console.error("map error:", e.error);
});

const mapReady = new Promise<void>((resolve) => map.on("load", () => resolve()));

map.on("load", () => {
  new maplibregl.Marker({ color: "#0b6e99", scale: 0.7 })
    .setLngLat([home_port.lon, home_port.lat])
    .setPopup(new maplibregl.Popup().setText(home_port.name))
    .addTo(map);
  if (root.dataset.mapState !== "error") root.dataset.mapState = "loaded";
});

// --- Grids ---------------------------------------------------------------------------------------

const gridCache = new Map<string, Promise<ValueGrid>>();

function loadGrid(run: Run, layer: string): Promise<ValueGrid> | null {
  const e = okLayer(run, layer);
  if (!e) return null;
  const url = new URL(e.grid!, DATA_BASE).href;
  let p = gridCache.get(url);
  if (!p) {
    p = fetchGrid(url, new URL(e.header!, DATA_BASE).href);
    p.catch(() => gridCache.delete(url)); // let a later attempt retry
    gridCache.set(url, p);
    while (gridCache.size > 24) gridCache.delete(gridCache.keys().next().value!);
  }
  return p;
}

const canvas = document.createElement("canvas");

function imageCoords(g: ValueGrid): [[number, number], [number, number], [number, number], [number, number]] {
  const [w, s, e, n] = g.header.bbox;
  return [
    [w, n],
    [e, n],
    [e, s],
    [w, s],
  ];
}

function firstSymbolLayer(): string | undefined {
  return map.getStyle().layers.find((l) => l.type === "symbol")?.id;
}

function draw(): void {
  const g = state.current;
  if (!g || state.layer === "none") return;
  const def = LAYERS[state.layer];
  const { width, height } = g.header;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d")!;
  const img = ctx.createImageData(width, height);
  colorize(g.values, def.toDisplay, state.scales[state.layer], buildLut(def.ramp), img.data);
  ctx.putImageData(img, 0, 0);
  const url = canvas.toDataURL();
  const src = map.getSource("data") as maplibregl.ImageSource | undefined;
  if (src) {
    src.updateImage({ url, coordinates: imageCoords(g) });
  } else {
    map.addSource("data", { type: "image", url, coordinates: imageCoords(g) });
    map.addLayer(
      {
        id: "data",
        type: "raster",
        source: "data",
        paint: { "raster-resampling": "linear", "raster-fade-duration": 0 },
      },
      firstSymbolLayer(), // under place labels
    );
  }
  map.setLayoutProperty("data", "visibility", "visible");
}

async function show(): Promise<void> {
  const token = ++state.token;
  const run = currentRun();
  updateStatus();
  updateLegend();
  if (state.layer === "none" || !run) {
    if (map.getLayer("data")) map.setLayoutProperty("data", "visibility", "none");
    return;
  }
  const p = loadGrid(run, LAYERS[state.layer].grid);
  if (!p) {
    state.current = null;
    if (map.getLayer("data")) map.setLayoutProperty("data", "visibility", "none");
    return;
  }
  try {
    const g = await p;
    await mapReady;
    if (token !== state.token) return;
    state.current = g;
    draw();
    root.dataset.dataState = "loaded";
  } catch (e) {
    if (token !== state.token) return;
    root.dataset.dataState = "error";
    console.error("grid load failed:", e);
    el.status.textContent = `Couldn't load this layer: ${(e as Error).message}`;
  }
}

// --- Panel ---------------------------------------------------------------------------------------

function currentRun(): Run | null {
  return state.manifest?.runs[state.runIndex] ?? null;
}

function updateLegend(): void {
  if (state.layer === "none") {
    el.legend.classList.add("hidden");
    return;
  }
  el.legend.classList.remove("hidden");
  const def = LAYERS[state.layer];
  const s = state.scales[state.layer];
  const ctx = el.legendBar.getContext("2d")!;
  for (let i = 0; i < el.legendBar.width; i++) {
    const [r, g, b] = def.ramp(i / (el.legendBar.width - 1));
    ctx.fillStyle = `rgb(${r},${g},${b})`;
    ctx.fillRect(i, 0, 1, el.legendBar.height);
  }
  el.min.value = String(s.min);
  el.max.value = String(s.max);
  el.min.step = el.max.step = s.log ? "any" : "0.5";
  el.units.textContent = def.units + (s.log ? " (log)" : "");
}

function updateStatus(): void {
  const run = currentRun();
  if (!run) return;
  const lines: string[] = [];
  const runTime = parseRunLabel(run.t);
  lines.push(`Run ${formatTime(runTime)}`);
  if (state.layer === "sst") {
    const e = okLayer(run, "sst_24h");
    if (e) {
      const scene = e.data_time ? formatTime(new Date(e.data_time)) : "?";
      const clear = e.clear_frac != null ? `, ${Math.round(e.clear_frac * 100)}% clear` : "";
      lines.push(`GOES-18, newest clear pixel in ${e.window_h ?? 24} h. Newest scene ${scene}${clear}.`);
    } else {
      lines.push(`Water temp not available in this run${errorOf(run, "sst")}.`);
    }
  } else if (state.layer === "chl") {
    const e = okLayer(run, "chl_gapfilled");
    const interp = okLayer(run, "chl_interp");
    if (e) {
      const filled =
        typeof interp?.filled_frac === "number" ? `, ${Math.round(interp.filled_frac * 100)}% gap-filled` : "";
      lines.push(`Daily chlorophyll for ${e.data_date ?? "?"} (Copernicus${filled}).`);
    } else {
      lines.push(`Chlorophyll not available in this run${errorOf(run, "chl")}.`);
    }
  }
  el.status.textContent = lines.join(" · ");
}

function errorOf(run: Run, group: string): string {
  const e = run.layers[group];
  return e?.error ? ` (${e.error})` : "";
}

function fillRuns(): void {
  const m = state.manifest!;
  el.run.replaceChildren(
    ...m.runs.map((r, i) => {
      const o = document.createElement("option");
      o.value = String(i);
      o.textContent = formatTime(parseRunLabel(r.t)) + (i === 0 ? " (latest)" : "");
      return o;
    }),
  );
  el.run.value = String(state.runIndex);
  el.older.disabled = state.runIndex >= m.runs.length - 1;
  el.newer.disabled = state.runIndex <= 0;
}

function setRun(i: number): void {
  const n = state.manifest?.runs.length ?? 0;
  state.runIndex = Math.max(0, Math.min(n - 1, i));
  fillRuns();
  closePopup();
  void show();
}

function setScale(min: number, max: number): void {
  if (state.layer === "none" || !(min < max) || (state.scales[state.layer].log && min <= 0)) {
    updateLegend(); // reject: restore the inputs
    return;
  }
  const s = state.scales[state.layer];
  s.min = min;
  s.max = max;
  localStorage.setItem(`scale.${state.layer}`, JSON.stringify([min, max]));
  updateLegend();
  draw();
}

el.collapse.addEventListener("click", () => {
  const collapsed = el.panel.classList.toggle("collapsed");
  el.collapse.title = collapsed ? "Show panel" : "Hide panel";
  el.collapse.setAttribute("aria-expanded", String(!collapsed));
});
for (const input of document.querySelectorAll<HTMLInputElement>('input[name="layer"]')) {
  input.addEventListener("change", () => {
    state.layer = input.value as LayerKey | "none";
    void show();
  });
}
el.run.addEventListener("change", () => setRun(Number(el.run.value)));
el.older.addEventListener("click", () => setRun(state.runIndex + 1));
el.newer.addEventListener("click", () => setRun(state.runIndex - 1));
el.min.addEventListener("change", () => setScale(Number(el.min.value), Number(el.max.value)));
el.max.addEventListener("change", () => setScale(Number(el.min.value), Number(el.max.value)));
el.reset.addEventListener("click", () => {
  if (state.layer !== "none") setScale(...LAYERS[state.layer].defaultRange);
});
el.fit.addEventListener("click", () => {
  const run = currentRun();
  if (state.layer === "none" || !run) return;
  const def = LAYERS[state.layer];
  const range = okLayer(run, def.grid)?.range;
  if (range) setScale(...def.fit(def.toDisplay(range[0]), def.toDisplay(range[1])));
});

// --- Tap to read -----------------------------------------------------------------------------------

let popup: maplibregl.Popup | null = null;
function closePopup(): void {
  popup?.remove();
  popup = null;
}

map.on("click", async (ev) => {
  const run = currentRun();
  if (!run) return;
  const { lng, lat } = ev.lngLat;
  const names = ["sst_24h", "sst_24h_age", "chl_gapfilled", "chl_interp"];
  const grids = await Promise.allSettled(names.map((n) => loadGrid(run, n) ?? Promise.reject(new Error("n/a"))));
  const at = (i: number) => {
    const r = grids[i];
    return r.status === "fulfilled" ? valueAt(r.value, lng, lat) : NaN;
  };
  const [sst, age, chl, interp] = names.map((_, i) => at(i));

  const div = document.createElement("div");
  div.className = "readout";
  const line = (html: string) => {
    const p = document.createElement("div");
    p.innerHTML = html;
    div.append(p);
  };
  line(`<span class="pos">${formatLatLon(lat, lng)}</span>`);
  if (!Number.isNaN(sst)) {
    const seen = new Date(parseRunLabel(run.t).getTime() - age * 3600_000);
    line(`<span class="big">${cToF(sst).toFixed(1)} °F</span> <span class="dim">(${sst.toFixed(1)} °C)</span>`);
    line(`<span class="dim">seen ${formatTime(seen, false)}, ${formatAgo(Date.now() - seen.getTime())}</span>`);
  } else {
    line(`<span class="dim">Water temp: no clear view in 24 h</span>`);
  }
  if (!Number.isNaN(chl)) {
    line(`Chl ${formatChl(chl)} mg/m³${interp === 1 ? ' <span class="dim">(gap-filled)</span>' : ""}`);
  }
  closePopup();
  popup = new maplibregl.Popup({ maxWidth: "240px" }).setLngLat(ev.lngLat).setDOMContent(div).addTo(map);
});

// --- Start ---------------------------------------------------------------------------------------

async function start(): Promise<void> {
  try {
    state.manifest = await fetchManifest(DATA_BASE);
  } catch (e) {
    root.dataset.dataState = "error";
    console.error("manifest load failed:", e);
    el.status.textContent = `Couldn't load the data list: ${(e as Error).message}`;
    return;
  }
  const m = state.manifest;
  if (!m.runs.length) {
    el.status.textContent = "No data published yet.";
    return;
  }
  const age = Date.now() - new Date(m.generated).getTime();
  if (age > STALE_MS) {
    el.banner.textContent = `Data last updated ${formatAgo(age)}. The pipeline may be stalled.`;
    el.banner.hidden = false;
  }
  fillRuns();
  await show();
}

void start();
