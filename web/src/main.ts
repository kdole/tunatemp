import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// MapLibre v6 loads its worker from a separate file. Vite won't bundle it unless we
// import it explicitly as an asset URL; without this the map stays blank.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "./style.css";
import { buildLut, colorize, fadeByAge, markFilled, mute, rdbu, turbo, viridis, type Ramp, type Scale } from "./lib/colormap";
import {
  cToF,
  formatAgo,
  formatBreak,
  formatChl,
  formatCarried,
  formatChlObs,
  buoyLabelTemp,
  formatBuoyObs,
  formatCurrent,
  formatLandmark,
  formatLatLon,
  formatPassStatus,
  formatSstStatus,
  formatSigned,
  formatTime,
  parseRunLabel,
  sourceName,
} from "./lib/format";
import { fetchFirstManifest, fetchManifest, okLayer, okVector, type Manifest, type Run } from "./lib/manifest";
import { fetchGrid, valueAt, type ValueGrid } from "./lib/valuegrid";
import { effectiveRange, fitSignificant, parseChoice, serializeChoice, type Range, type ScaleChoice } from "./lib/scale";
import { fetchGeoJSON, type FeatureCollection } from "./lib/vectors";
import { formatCourse, formatNm, outbound, rhumb, type LonLat } from "./lib/measure";
import { coverCamera } from "./lib/view";
import { dataBase } from "./lib/dataBase";
import { followRun } from "./lib/refresh";

maplibregl.setWorkerUrl(workerUrl);

const { bbox, home_port } = __REGION__;
// On localhost, `?data=<url>` points the app at another copy of the bucket (`tunatemp serve`).
const DATA_BASE = dataBase(location, import.meta.env.VITE_DATA_BASE as string | undefined);
const STALE_MS = 12 * 3600_000;
// Free vector base map, no key (ADR-015).
const BASE_STYLE = "https://tiles.openfreemap.org/styles/positron";

type LayerKey = "sst" | "chl" | "ssh";
type Window = 24 | 72;
// Chlorophyll: Copernicus daily gap-filled map, or the newest PACE pass alone (ADR-033).
type ChlMode = "daily" | "pass";
type Overlay = "fronts" | "iso" | "mur" | "fade" | "depth" | "marks";
type Currents = "off" | "1h" | "25h" | "geo";
const CURRENTS_LAYER: Record<Exclude<Currents, "off">, string> = {
  "1h": "currents_hfr_1h",
  "25h": "currents_hfr_25h",
  geo: "ssh_currents", // geostrophic, from altimetry (ADR-021)
};
// HF radar arrows thinned by zoom (pipeline `currents.thin_level`): every 4th cell when zoomed
// out, every 2nd in between, all of them close in. Keeps arrows ~20–45 px apart.
const CURRENT_TIERS = [
  { id: "currents-z2", minLevel: 2, minzoom: 0, maxzoom: 7 },
  { id: "currents-z1", minLevel: 1, minzoom: 7, maxzoom: 8 },
  { id: "currents-z0", minLevel: 0, minzoom: 8, maxzoom: 24 },
];

interface LayerDef {
  grid: (w: Window) => string; // layer name in the manifest
  units: string;
  ramp: Ramp;
  log: boolean;
  toDisplay: (v: number) => number; // stored units → display units
  fixedRange: Range; // Reset's range (display units)
  defaultChoice: ScaleChoice; // before the user picks Fit or a fixed range
  fit: (lo: number, hi: number) => [number, number]; // round a fitted range (display units)
}

const LAYERS: Record<LayerKey, LayerDef> = {
  sst: {
    grid: (w) => `sst_${w}h`,
    units: "°F",
    ramp: turbo,
    log: false,
    toDisplay: cToF,
    fixedRange: __DISPLAY__.sst_range_f,
    defaultChoice: { mode: "fit" },
    fit: (lo, hi) => [Math.floor(lo * 2) / 2, Math.ceil(hi * 2) / 2],
  },
  chl: {
    grid: () => (state.chlMode === "pass" ? "chl_pass" : "chl_gapfilled"),
    units: "mg/m³",
    ramp: viridis,
    log: true,
    toDisplay: (v) => v,
    fixedRange: __DISPLAY__.chl_range_mg_m3,
    defaultChoice: { mode: "fixed", range: __DISPLAY__.chl_range_mg_m3 },
    fit: (lo, hi) => fitSignificant(lo, hi), // outward, so the fitted ends stay inside the range
  },
  ssh: {
    grid: () => "ssh_anom",
    units: "cm",
    ramp: rdbu,
    log: false,
    toDisplay: (m) => m * 100,
    fixedRange: __DISPLAY__.ssh_range_cm,
    defaultChoice: { mode: "fit" },
    // Symmetric about 0 so white always means "at the area's average".
    fit: (lo, hi) => {
      const m = Math.max(1, Math.ceil(Math.max(Math.abs(lo), Math.abs(hi))));
      return [-m, m];
    },
  },
};

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const el = {
  panel: $("panel"),
  collapse: $<HTMLButtonElement>("collapse"),
  window: $("window"),
  chlmode: $("chlmode"),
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
  currents: $<HTMLSelectElement>("currents"),
  runBox: $("run-box"),
  notice: $("notice"), // problems only, always visible
  details: $<HTMLDetailsElement>("details"),
  status: $("status"), // everything about the run, inside `details`
  banner: $("banner"),
  overlays: {
    fronts: $<HTMLInputElement>("ov-fronts"),
    iso: $<HTMLInputElement>("ov-iso"),
    mur: $<HTMLInputElement>("ov-mur"),
    fade: $<HTMLInputElement>("ov-fade"),
    depth: $<HTMLInputElement>("ov-depth"),
    marks: $<HTMLInputElement>("ov-marks"),
  } as Record<Overlay, HTMLInputElement>,
};

const state = {
  manifest: null as Manifest | null,
  runIndex: 0,
  layer: "sst" as LayerKey,
  // New visitors start on 72 h (more clear water); a saved choice wins.
  window: (Number(localStorage.getItem("window")) === 24 ? 24 : 72) as Window,
  chlMode: (localStorage.getItem("chlmode") === "pass" ? "pass" : "daily") as ChlMode,
  overlays: { fronts: true, iso: false, mur: true, fade: false, depth: true, marks: true } as Record<Overlay, boolean>,
  currents: parseCurrents(localStorage.getItem("currents")),
  scales: {} as Record<LayerKey, Scale>,
  current: null as ValueGrid | null, // grid shown on the map
  age: null as ValueGrid | null, // its age grid (SST only), for fading
  mur: null as ValueGrid | null, // background under SST
  chlAge: null as ValueGrid | null, // days since each chl cell was last observed (0 = observed)
  buoys: null as Map<string, Record<string, unknown>> | null, // this run's readings by station ID
  buoyMaxAgeH: 6,
  token: 0, // guards against out-of-order loads
};

function parseCurrents(v: string | null): Currents {
  return v === "1h" || v === "25h" || v === "geo" ? v : "off";
}

function scaleChoice(key: LayerKey): ScaleChoice {
  return parseChoice(localStorage.getItem(`scale.${key}`), LAYERS[key].defaultChoice);
}

/** The run's 1st–99th percentile (from the manifest), rounded, in display units. */
function fittedRange(key: LayerKey, run: Run | null): Range | null {
  const d = LAYERS[key];
  const r = run ? okLayer(run, d.grid(state.window))?.range : undefined;
  return r ? d.fit(d.toDisplay(r[0]), d.toDisplay(r[1])) : null;
}

/** Colour ranges for this run: fitted to it in Fit mode, else the fixed range. */
function syncScales(run: Run | null): void {
  for (const key of Object.keys(LAYERS) as LayerKey[]) {
    const d = LAYERS[key];
    const [min, max] = effectiveRange(scaleChoice(key), fittedRange(key, run), d.fixedRange);
    state.scales[key] = { min, max, log: d.log };
  }
}
syncScales(null);
for (const k of Object.keys(state.overlays) as Overlay[]) {
  const saved = localStorage.getItem(`overlay.${k}`);
  if (saved != null) state.overlays[k] = saved === "1";
}
// Saved from before depths and isotherms became exclusive: isotherms (off by default) were chosen.
if (state.overlays.iso) state.overlays.depth = false;
for (const k of Object.keys(state.overlays) as Overlay[]) el.overlays[k].checked = state.overlays[k];
for (const input of document.querySelectorAll<HTMLInputElement>('input[name="window"]')) {
  input.checked = Number(input.value) === state.window;
}
for (const input of document.querySelectorAll<HTMLInputElement>('input[name="chlmode"]')) {
  input.checked = input.value === state.chlMode;
}
el.currents.value = state.currents;
// A layer tapped before this script ran (the panel is drawn first) has no change event: adopt it.
state.layer = (document.querySelector<HTMLInputElement>('input[name="layer"]:checked')?.value ?? "sst") as LayerKey;
syncLayerControls();

/** Show the options of the selected layer only (24/72 h for Temp, Daily/Latest pass for Chlorophyll). */
function syncLayerControls(): void {
  el.window.classList.toggle("hidden", state.layer !== "sst");
  el.chlmode.classList.toggle("hidden", state.layer !== "chl");
}

// --- Map ---------------------------------------------------------------------------------------

// Open zoomed in until the region fills the screen (on a phone: no empty strips above and below).
const mapEl = $("map");
const startView = coverCamera(bbox, mapEl.clientWidth, mapEl.clientHeight);
const map = new maplibregl.Map({
  container: mapEl,
  style: BASE_STYLE,
  center: startView.center,
  zoom: startView.zoom,
  attributionControl: { compact: true },
  // A flat, north-up chart: no tilt (two-finger drag on a trackpad/phone, right-drag, Shift+arrows)
  // and no rotation (two-finger twist, Ctrl/right-drag). 3D perspective adds nothing to 2D data
  // layers and distorts distances; with the compass hidden there'd be no way back to north-up.
  maxPitch: 0,
  touchPitch: false,
  dragRotate: false,
});
map.touchZoomRotate.disableRotation();
map.keyboard.disableRotation();
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
// maxZoom: show where you are among the fishing grounds, not the street you're on.
map.addControl(
  new maplibregl.GeolocateControl({
    trackUserLocation: true,
    fitBoundsOptions: { maxZoom: 9 },
  }),
  "top-right",
);
map.addControl(new maplibregl.ScaleControl({ unit: "nautical" }), "bottom-left");

// Map credits start open (MapLibre's compact attribution) and fold into the (i) button after 5 s or
// at the first tap, pan or zoom, as the OSM attribution guidelines allow (§1.5.2). MapLibre itself
// only folds them on a drag, so on a phone they covered the bottom of the map. Once only, so the
// (i) button keeps working as a toggle afterwards.
{
  let done = false;
  const fold = () => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    document.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
    for (const ev of ["click", "zoomstart", "dragstart"] as const) map.off(ev, fold);
  };
  const timer = setTimeout(fold, 5000);
  for (const ev of ["click", "zoomstart", "dragstart"] as const) map.on(ev, fold);
}

// State for the browser smoke test (scripts/smoke.mjs) and debugging:
// <html data-map-state="loading|loaded|error" data-data-state="loading|loaded|error"
//  data-fronts="<number of front lines drawn>" data-currents="<number of current arrows>">.
const root = document.documentElement;
root.dataset.mapState = "loading";
root.dataset.dataState = "loading";
map.on("error", (e) => {
  root.dataset.mapState = "error";
  console.error("map error:", e.error);
});

// Our sources and layers need only the style, not the base map's tiles, sprite and fonts ("load"
// waits for those: on a slow link the label fonts came ~3 s after the SST grid, ADR-037).
const mapReady = new Promise<void>((resolve) => map.once("style.load", () => resolve()));

/** Popup content for a plain label, laid out like the tap readout (clear of the close button). */
function popupText(text: string): HTMLElement {
  const div = document.createElement("div");
  div.className = "readout";
  const line = document.createElement("div");
  line.textContent = text;
  div.append(line);
  return div;
}

const EMPTY: FeatureCollection = { type: "FeatureCollection", features: [] };

const portPopup = new maplibregl.Popup().setDOMContent(popupText(home_port.name));
const portMarker = new maplibregl.Marker({ color: "#0b6e99", scale: 0.7 }).setLngLat([home_port.lon, home_port.lat]).setPopup(portPopup);

void mapReady.then(() => {
  portMarker.addTo(map);
  // The base map's state/county lines (admin levels 3–6, from zoom 8): California's county lines
  // run out to sea untagged as maritime, so they crossed our data. Not needed for fishing.
  if (map.getLayer("boundary_3")) map.removeLayer("boundary_3");
  addLandLayers();
  addVectorLayers();
  addStaticLayers();
  addMeasureLayer();
  if (root.dataset.mapState !== "error") root.dataset.mapState = "loaded";
});

function firstSymbolLayer(): string | undefined {
  return map.getStyle().layers.find((l) => l.type === "symbol")?.id;
}

/**
 * Land drawn over our data (ADR-027). The base map's land is its background, so there is no land
 * shape to raise; `land.geojson` is OSM land for the region (pipeline/notebooks/build_land.py),
 * matching the base map's coast. Order: water → our rasters and lines → inland water (bays and
 * lagoons behind narrow mouths) → land → lakes (redrawn, they were under it) → the base map's land
 * cover, roads and labels. The pipeline fills the cells along the coast, so there are no gaps.
 */
function addLandLayers(): void {
  const layers = map.getStyle().layers;
  const w = layers.findIndex((l) => l.id === "water");
  const above = w >= 0 ? layers[w + 1]?.id : firstSymbolLayer();
  const water = layers[w];
  const bg = layers.find((l) => l.type === "background");
  const color = (bg?.paint as { "background-color"?: string } | undefined)?.["background-color"] ?? "#f2f3f0";
  const kind = (k: string): maplibregl.FilterSpecification => ["==", ["get", "kind"], k];
  map.addSource("land", { type: "geojson", data: `${import.meta.env.BASE_URL}land.geojson` });
  // Bays, lagoons and harbours behind a narrow mouth (Tomales Bay, Bolinas Lagoon…): plain water
  // over the data, like SF Bay. Then land, added after so it sits above.
  const waterPaint = water?.type === "fill" ? water.paint : { "fill-color": "#c2c8ca" };
  map.addLayer({ id: "inland-water", type: "fill", source: "land", filter: kind("inland_water"), paint: waterPaint }, above);
  map.addLayer({ id: "land", type: "fill", source: "land", filter: kind("land"), paint: { "fill-color": color } }, above);
  // Lakes and rivers only: the sea stays under our layers. (Not the base map's `park` layer: it
  // holds the marine sanctuaries, which positron hides under its water.)
  if (water?.type === "fill") {
    const filter = ["all", water.filter ?? true, ["!=", ["get", "class"], "ocean"]];
    map.addLayer({ ...water, id: "lakes-over-land", filter } as maplibregl.FillLayerSpecification, above);
  }
}

/** What covers the data at a tap: "land", "inland_water" (both hold filled-in copies), or null. */
function coverAt(point: maplibregl.PointLike): "land" | "inland_water" | null {
  const ids = ["land", "inland-water"].filter((id) => map.getLayer(id));
  if (!ids.length) return null;
  const f = map.queryRenderedFeatures(point, { layers: ids })[0];
  return (f?.properties?.kind as "land" | "inland_water" | undefined) ?? null;
}

/** Isotherms and fronts go above the colour layers but under the land and inland water (or,
 * without them, the base map's place labels). */
function addVectorLayers(): void {
  const below = map.getLayer("inland-water") ? "inland-water" : firstSymbolLayer();
  map.addSource("isotherms", { type: "geojson", data: EMPTY });
  map.addSource("fronts", { type: "geojson", data: EMPTY });
  map.addLayer(
    {
      id: "iso-minor",
      type: "line",
      source: "isotherms",
      minzoom: 8,
      filter: ["!", ["get", "major"]],
      paint: {
        "line-color": "#1d2b33",
        "line-opacity": 0.45,
        "line-width": 0.6,
      },
    },
    below,
  );
  map.addLayer(
    {
      id: "iso-major",
      type: "line",
      source: "isotherms",
      filter: ["get", "major"],
      paint: {
        "line-color": "#1d2b33",
        "line-opacity": 0.6,
        "line-width": 1.1,
      },
    },
    below,
  );
  map.addLayer(
    {
      id: "fronts-casing",
      type: "line",
      source: "fronts",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": "#ffffff",
        "line-opacity": 0.85,
        "line-width": ["interpolate", ["linear"], ["coalesce", ["get", "grad_c_km"], 0.15], 0.15, 4, 0.4, 6],
      },
    },
    below,
  );
  map.addLayer(
    {
      id: "fronts",
      type: "line",
      source: "fronts",
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": "#111111",
        "line-width": ["interpolate", ["linear"], ["coalesce", ["get", "grad_c_km"], 0.15], 0.15, 1.8, 0.4, 3.5],
      },
    },
    below,
  );
  map.addImage("current-arrow", arrowImage(), { pixelRatio: 2 });
  map.addSource("currents", { type: "geojson", data: EMPTY });
  for (const t of CURRENT_TIERS) {
    map.addLayer(
      {
        id: t.id,
        type: "symbol",
        source: "currents",
        minzoom: t.minzoom,
        maxzoom: t.maxzoom,
        filter: [">=", ["get", "z"], t.minLevel],
        layout: {
          "icon-image": "current-arrow",
          "icon-rotate": ["get", "dir_deg"],
          "icon-rotation-alignment": "map",
          "icon-allow-overlap": true,
          "icon-ignore-placement": true,
          // Arrow length by speed: 0.5 m/s (~1 kn) = full size.
          "icon-size": ["interpolate", ["linear"], ["get", "speed_m_s"], 0, 0.35, 0.5, 1, 1, 1.4],
        },
      },
      below,
    );
  }
  // Labels need the base style's glyphs (the smoke test's stub style has none).
  if (map.getStyle().glyphs) {
    map.addLayer({
      id: "iso-labels",
      type: "symbol",
      source: "isotherms",
      filter: ["get", "major"],
      layout: {
        "symbol-placement": "line",
        "symbol-spacing": 300,
        "text-field": ["concat", ["to-string", ["get", "temp_f"]], "°"],
        "text-font": ["Noto Sans Regular"],
        "text-size": 11,
      },
      paint: {
        "text-color": "#1d2b33",
        "text-halo-color": "#ffffff",
        "text-halo-width": 1.5,
      },
    });
  }
}

// --- Landmarks and depth contours (static, ADR-028) -------------------------------------------------

const DEPTH_LAYERS = ["depth-minor", "depth-major", "depth-labels"];
const MARK_LAYERS = ["buoys", "buoy-labels", "landmarks"];
const MARK_TAP_LAYERS = ["buoys", "landmarks"];
const SEAFLOOR_INK = "#1b3a5c";
const DEPTH_INK = "#121c24";

/**
 * Depth contours (fathoms) just above the colour layers, under isotherms and fronts; landmarks and
 * buoys on top of everything. Both files are built once by pipeline/notebooks/build_landmarks.py.
 * Labels declutter by `rank` (1 first), so zoomed out only the main banks, seamounts and canyons
 * show.
 */
function addStaticLayers(): void {
  const below = map.getLayer("iso-minor") ? "iso-minor" : firstSymbolLayer();
  const glyphs = !!map.getStyle().glyphs;
  // NOAA data (ETOPO depths, NDBC buoys) is public domain: no credit line (ADR-031).
  map.addSource("depth", { type: "geojson", data: EMPTY });
  // Feature names from Marine Regions (CC BY 4.0), which carries the GEBCO gazetteer names (ADR-028).
  map.addSource("landmarks", { type: "geojson", data: EMPTY, attribution: "Names: Marine Regions / GEBCO" });
  const line = (id: string, major: boolean): maplibregl.LineLayerSpecification => ({
    id,
    type: "line",
    source: "depth",
    minzoom: major ? 0 : 7,
    filter: major ? ["get", "major"] : ["!", ["get", "major"]],
    layout: { "line-join": "round" },
    // Solid near-black lines, as on fishing charts: they read over every colour scale. Isotherms
    // are switched off while depths are on (and vice versa), so the two can't be confused.
    paint: {
      "line-color": DEPTH_INK,
      "line-opacity": major ? 0.85 : 0.65,
      "line-width": ["interpolate", ["linear"], ["zoom"], 6, major ? 0.8 : 0.5, 10, major ? 1.4 : 1],
    },
  });
  map.addLayer(line("depth-minor", false), below);
  map.addLayer(line("depth-major", true), below);
  const isBuoy: maplibregl.ExpressionSpecification = ["==", ["get", "kind"], "buoy"];
  map.addLayer({
    id: "buoys",
    type: "circle",
    source: "landmarks",
    filter: isBuoy,
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 6, 3.5, 10, 5.5],
      "circle-color": "#ffd23f",
      "circle-stroke-color": "#1d2b33",
      "circle-stroke-width": 1.2,
    },
  });
  for (const [name, img] of Object.entries(markImages())) map.addImage(name, img, { pixelRatio: 2 });
  const peak: maplibregl.ExpressionSpecification = ["in", ["get", "kind"], ["literal", ["bank", "seamount", "shoal", "knoll"]]];
  map.addLayer({
    id: "landmarks",
    type: "symbol",
    source: "landmarks",
    filter: ["!", isBuoy],
    layout: {
      "icon-image": ["case", peak, "lm-peak", ["==", ["get", "kind"], "spot"], "lm-spot", "lm-none"],
      "icon-allow-overlap": true,
      "symbol-sort-key": ["get", "rank"],
      ...(glyphs
        ? {
            "text-field": ["get", "name"],
            "text-font": ["Noto Sans Italic"],
            "text-size": ["interpolate", ["linear"], ["zoom"], 6, 10, 10, 12.5],
            "text-anchor": ["case", ["any", peak, ["==", ["get", "kind"], "spot"]], "left", "center"],
            "text-offset": ["case", ["any", peak, ["==", ["get", "kind"], "spot"]], ["literal", [0.7, 0]], ["literal", [0, 0]]],
            "text-max-width": 8,
          }
        : {}),
    },
    paint: { "text-color": SEAFLOOR_INK, "text-halo-color": "#ffffff", "text-halo-width": 1.4 },
  });
  if (!glyphs) return; // the smoke test's stub style has no fonts
  map.addLayer(
    {
      id: "depth-labels",
      type: "symbol",
      source: "depth",
      minzoom: 8,
      layout: {
        "symbol-placement": "line",
        "symbol-spacing": 350,
        "text-field": ["concat", ["to-string", ["get", "depth_fm"]], " fm"],
        "text-font": ["Noto Sans Regular"],
        "text-size": 10,
      },
      paint: { "text-color": DEPTH_INK, "text-halo-color": "#ffffff", "text-halo-width": 1.3 },
    },
    "buoys",
  );
  map.addLayer(
    {
      id: "buoy-labels",
      type: "symbol",
      source: "landmarks",
      minzoom: 7,
      filter: isBuoy,
      layout: {
        "text-field": ["coalesce", ["get", "label"], ["get", "id"]],
        "text-font": ["Noto Sans Regular"],
        "text-size": 10.5,
        "text-anchor": "left",
        "text-offset": [0.7, 0],
      },
      paint: { "text-color": "#1d2b33", "text-halo-color": "#ffffff", "text-halo-width": 1.4 },
    },
    "landmarks",
  );
}

/** Icons for landmarks, at 2×: a peak triangle (banks, seamounts), a diamond (own spots), and an
 * empty image for text-only labels (canyons, ridges). */
function markImages(): Record<string, ImageData> {
  const draw = (path: (ctx: CanvasRenderingContext2D) => void, fill: string): ImageData => {
    const c = document.createElement("canvas");
    c.width = c.height = 22;
    const ctx = c.getContext("2d")!;
    ctx.beginPath();
    path(ctx);
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#ffffff";
    ctx.stroke();
    return ctx.getImageData(0, 0, 22, 22);
  };
  const empty = document.createElement("canvas").getContext("2d")!.createImageData(2, 2);
  return {
    "lm-peak": draw((x) => (x.moveTo(11, 3), x.lineTo(19.5, 18), x.lineTo(2.5, 18)), SEAFLOOR_INK),
    "lm-spot": draw((x) => (x.moveTo(11, 2), x.lineTo(20, 11), x.lineTo(11, 20), x.lineTo(2, 11)), "#e8590c"),
    "lm-none": empty,
  };
}

let staticMarks: FeatureCollection | null = null;

/** The landmarks source: the static file, with each buoy labelled by its ID and, when this run
 * has a reading, its water temperature ("46026 63.9°"). */
function refreshMarks(): void {
  if (!staticMarks) return;
  const features = staticMarks.features.map((f) => {
    const p = f.properties ?? {};
    if (p.kind !== "buoy") return f;
    const temp = buoyLabelTemp(state.buoys?.get(String(p.id)) ?? {});
    return { ...f, properties: { ...p, label: temp ? `${p.id} ${temp}` : String(p.id) } };
  });
  (map.getSource("landmarks") as maplibregl.GeoJSONSource | undefined)?.setData({ ...staticMarks, features });
}

async function loadStatic(): Promise<void> {
  const url = (f: string) => `${import.meta.env.BASE_URL}${f}`;
  const [depth, marks] = await Promise.all([
    optional(fetchGeoJSON(url("depth.geojson")), "depth contours"),
    optional(fetchGeoJSON(url("landmarks.geojson")), "landmarks"),
  ]);
  await mapReady;
  (map.getSource("depth") as maplibregl.GeoJSONSource | undefined)?.setData(depth ?? EMPTY);
  staticMarks = marks;
  refreshMarks();
  root.dataset.depth = String(depth?.features.length ?? 0); // for the smoke test
  root.dataset.landmarks = String(marks?.features.length ?? 0);
}

function showStatic(): void {
  if (!map.getLayer("landmarks")) return;
  for (const [ids, on] of [
    [DEPTH_LAYERS, state.overlays.depth],
    [MARK_LAYERS, state.overlays.marks],
  ] as const) {
    for (const id of ids) if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  }
}

/** A white arrow with a dark outline pointing north (up), drawn at 2× for sharp edges. */
function arrowImage(): ImageData {
  const w = 24;
  const h = 44;
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  const m = w / 2;
  ctx.beginPath();
  ctx.moveTo(m, 2); // tip
  ctx.lineTo(w - 3, 18);
  ctx.lineTo(m + 2.5, 18);
  ctx.lineTo(m + 2.5, h - 2);
  ctx.lineTo(m - 2.5, h - 2);
  ctx.lineTo(m - 2.5, 18);
  ctx.lineTo(3, 18);
  ctx.closePath();
  ctx.fillStyle = "#ffffff";
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.lineJoin = "round";
  ctx.strokeStyle = "#1d2b33";
  ctx.stroke();
  return ctx.getImageData(0, 0, w, h);
}

// --- Data loading --------------------------------------------------------------------------------

const gridCache = new Map<string, Promise<ValueGrid>>();
const vectorCache = new Map<string, Promise<FeatureCollection>>();

function cached<T>(cache: Map<string, Promise<T>>, url: string, load: () => Promise<T>): Promise<T> {
  let p = cache.get(url);
  if (!p) {
    p = load();
    p.catch(() => cache.delete(url)); // let a later attempt retry
    cache.set(url, p);
    while (cache.size > 24) cache.delete(cache.keys().next().value!);
  }
  return p;
}

function loadGrid(run: Run, layer: string): Promise<ValueGrid> | null {
  const e = okLayer(run, layer);
  if (!e) return null;
  const url = new URL(e.grid!, DATA_BASE).href;
  return cached(gridCache, url, () => fetchGrid(url, new URL(e.header!, DATA_BASE).href));
}

/** Whether `layer`'s grid is already loaded or loading (so waiting for it costs no download). */
function gridCached(run: Run, layer: string): boolean {
  const e = okLayer(run, layer);
  return !!e && gridCache.has(new URL(e.grid!, DATA_BASE).href);
}

function loadVector(run: Run, layer: string): Promise<FeatureCollection> | null {
  const e = okVector(run, layer);
  if (!e) return null;
  const url = new URL(e.geojson!, DATA_BASE).href;
  return cached(vectorCache, url, () => fetchGeoJSON(url));
}

/** Resolves to null instead of rejecting: optional layers must not block the main one. */
async function optional<T>(p: Promise<T> | null, what: string): Promise<T | null> {
  if (!p) return null;
  try {
    return await p;
  } catch (e) {
    console.warn(`${what} failed to load:`, e);
    return null;
  }
}

// --- Drawing -------------------------------------------------------------------------------------

type Corners = [[number, number], [number, number], [number, number], [number, number]];

function imageCoords(g: ValueGrid): Corners {
  const [w, s, e, n] = g.header.bbox;
  return [
    [w, n],
    [e, n],
    [e, s],
    [w, s],
  ];
}

const canvases: Record<string, HTMLCanvasElement> = {};

/** Put RGBA pixels for grid `g` into image layer `id` (created on first use, below `before`). */
function setImage(id: string, g: ValueGrid, paint: (rgba: Uint8ClampedArray) => void, before?: string): void {
  const canvas = (canvases[id] ??= document.createElement("canvas"));
  const { width, height } = g.header;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d")!;
  const img = ctx.createImageData(width, height);
  paint(img.data);
  ctx.putImageData(img, 0, 0);
  const url = canvas.toDataURL();
  const src = map.getSource(id) as maplibregl.ImageSource | undefined;
  if (src) {
    src.updateImage({ url, coordinates: imageCoords(g) });
  } else {
    map.addSource(id, { type: "image", url, coordinates: imageCoords(g) });
    map.addLayer(
      {
        id,
        type: "raster",
        source: id,
        paint: { "raster-resampling": "linear", "raster-fade-duration": 0 },
      },
      before,
    );
  }
  map.setLayoutProperty(id, "visibility", "visible");
}

function hide(id: string): void {
  if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", "none");
}

/** Lowest of our vector layers (depth contours, else isotherms), so rasters always sit under the
 * lines. */
function vectorFloor(): string | undefined {
  return ["depth-minor", "iso-minor"].find((id) => map.getLayer(id)) ?? firstSymbolLayer();
}

function draw(): void {
  const g = state.current;
  if (!g) return;
  const def = LAYERS[state.layer];
  const scale = state.scales[state.layer];
  const lut = buildLut(def.ramp);
  setImage(
    "data",
    g,
    (rgba) => {
      colorize(g.values, def.toDisplay, scale, lut, rgba);
      if (state.layer === "sst" && state.overlays.fade && state.age) {
        fadeByAge(rgba, state.age.values, state.window);
      }
      // "Fill gaps" off on chlorophyll = observed cells only; on = filled cells hatched.
      if (state.layer === "chl" && state.chlAge) {
        markFilled(rgba, state.chlAge.values, g.header.width, !state.overlays.mur);
      }
    },
    vectorFloor(),
  );
  const mur = state.mur;
  if (state.layer === "sst" && state.overlays.mur && mur) {
    setImage(
      "mur",
      mur,
      (rgba) => {
        colorize(mur.values, def.toDisplay, scale, lut, rgba);
        mute(rgba, 0.6, 225, mur.header.width);
      },
      "data",
    );
  } else {
    hide("mur");
  }
}

/**
 * The Copernicus Marine licence asks for a credit wherever its data is shown (chlorophyll, sea
 * height, altimetry currents; ADR-031). MapLibre lists a source's attribution only while a visible
 * layer uses it, so an empty source with a layer whose visibility follows those layers carries it.
 */
function setCopernicusCredit(on: boolean): void {
  if (!map.getSource("copernicus")) {
    map.addSource("copernicus", {
      type: "geojson",
      data: EMPTY,
      attribution: "Chlorophyll, sea height: generated using E.U. Copernicus Marine Service Information",
    });
    map.addLayer({ id: "copernicus-credit", type: "circle", source: "copernicus", layout: { visibility: "none" } });
  }
  map.setLayoutProperty("copernicus-credit", "visibility", on ? "visible" : "none");
}

function setVectors(id: "fronts" | "isotherms" | "currents", fc: FeatureCollection | null): void {
  (map.getSource(id) as maplibregl.GeoJSONSource | undefined)?.setData(fc ?? EMPTY);
}

async function show(): Promise<void> {
  const token = ++state.token;
  const run = currentRun();
  syncScales(run);
  updateStatus();
  updateLegend();
  syncLayerControls();
  if (!run) return;

  const w = state.window;
  const vectors = Promise.all([
    state.overlays.fronts ? optional(loadVector(run, `fronts_${w}h`), "fronts") : null,
    state.overlays.iso ? optional(loadVector(run, `isotherms_${w}h`), "isotherms") : null,
    state.currents !== "off" ? optional(loadVector(run, CURRENTS_LAYER[state.currents]), "currents") : null,
    state.overlays.marks ? optional(loadVector(run, "buoys"), "buoys") : null,
  ]);

  const p = loadGrid(run, LAYERS[state.layer].grid(w));
  if (!p) {
    state.current = null;
    hide("data");
    hide("mur");
  } else {
    const isSst = state.layer === "sst";
    const chlAge = state.layer === "chl" && state.chlMode === "daily" ? chlAgeLayer(run) : null;
    // The MUR background (~110 KB) only fills SST's gaps: unless it's already here, draw SST first
    // and fetch MUR after it, so the two don't share a slow connection (ADR-037).
    const murWanted = isSst && state.overlays.mur;
    const murNow = murWanted && gridCached(run, "mur_bg");
    try {
      const [g, age, mur, obsAge] = await Promise.all([
        p,
        isSst && state.overlays.fade ? optional(loadGrid(run, `sst_${w}h_age`), "age") : null,
        murNow ? optional(loadGrid(run, "mur_bg"), "MUR") : null,
        chlAge ? optional(loadGrid(run, chlAge), "chl observed/filled") : null,
      ]);
      await mapReady;
      if (token !== state.token) return;
      state.current = g;
      state.age = age;
      state.mur = mur;
      state.chlAge = obsAge;
      draw();
      root.dataset.dataState = "loaded";
      if (murWanted && !murNow) {
        void optional(loadGrid(run, "mur_bg"), "MUR").then((m) => {
          if (token !== state.token || !m) return;
          state.mur = m;
          draw();
        });
      }
    } catch (e) {
      if (token !== state.token) return;
      root.dataset.dataState = "error";
      console.error("grid load failed:", e);
      setNotice(`Couldn't load this layer: ${(e as Error).message}`);
    }
  }

  const [fronts, iso, currents, buoys] = await vectors;
  await mapReady;
  if (token !== state.token) return;
  setBuoys(run, buoys);
  setVectors("fronts", fronts);
  setVectors("isotherms", iso);
  setVectors("currents", currents);
  setCopernicusCredit((state.layer === "chl" && state.chlMode === "daily") || state.layer === "ssh" || state.currents === "geo");
  root.dataset.fronts = String(fronts?.features.length ?? 0); // for the smoke test
  root.dataset.currents = String(currents?.features.length ?? 0);
}

/** This run's buoy readings (ADR-029), for the map labels and the tap readout. */
function setBuoys(run: Run, fc: FeatureCollection | null): void {
  state.buoys = fc
    ? new Map(fc.features.map((f) => [String(f.properties?.id), (f.properties ?? {}) as Record<string, unknown>]))
    : null;
  const age = okVector(run, "buoys")?.max_age_h;
  state.buoyMaxAgeH = typeof age === "number" ? age : 6;
  refreshMarks();
  root.dataset.buoys = String(fc?.features.filter((f) => typeof f.properties?.wtmp_c === "number").length ?? 0);
}

// --- Panel ---------------------------------------------------------------------------------------

/** The chlorophyll observed/filled grid: days since observed, or (runs before 2026-12-04) a
 * 0/1 filled flag, which `markFilled` and `formatChlObs` read the same way. */
function chlAgeLayer(run: Run): string | null {
  return ["chl_obs_age_d", "chl_interp"].find((n) => okLayer(run, n)) ?? null;
}

function currentRun(): Run | null {
  return state.manifest?.runs[state.runIndex] ?? null;
}

function updateLegend(): void {
  const def = LAYERS[state.layer];
  const s = state.scales[state.layer];
  const ctx = el.legendBar.getContext("2d")!;
  for (let i = 0; i < el.legendBar.width; i++) {
    const [r, g, b] = def.ramp(i / (el.legendBar.width - 1));
    ctx.fillStyle = `rgb(${r},${g},${b})`;
    ctx.fillRect(i, 0, 1, el.legendBar.height);
  }
  const fitting = scaleChoice(state.layer).mode === "fit";
  el.fit.classList.toggle("on", fitting);
  el.fit.setAttribute("aria-pressed", String(fitting));
  const [lo, hi] = def.fixedRange;
  el.reset.title = `Fixed colour range ${lo}–${hi} ${def.units}`;
  el.min.value = String(s.min);
  el.max.value = String(s.max);
  el.min.step = el.max.step = s.log ? "any" : state.layer === "ssh" ? "1" : "0.5";
  el.units.textContent = def.units + (s.log ? " (log)" : "");
}

/** The line under the run picker for what the user must see with Details closed; "" hides it. */
function setNotice(text: string): void {
  el.notice.textContent = text;
  el.notice.hidden = !text;
}

/** Fill Details with the run's status, and the notice with what's switched on but missing. */
function updateStatus(): void {
  const run = currentRun();
  if (!run) return;
  const lines: string[] = [];
  const missing: string[] = [];
  // The notice names what's missing; the reason (often a long download error) is in Details.
  const unavailable = (what: string, group?: string) => {
    missing.push(`${what} not available in this run.`);
    lines.push(`${what} not available in this run${group ? errorOf(run, group) : ""}.`);
  };
  const runTime = parseRunLabel(run.t);
  const newest = state.runIndex > 0 ? state.manifest?.runs[0] : null;
  lines.push(`Run ${formatTime(runTime)}` + (newest ? ` (newest: ${formatTime(parseRunLabel(newest.t))})` : ""));
  const w = state.window;
  if (state.layer === "sst") {
    const e = okLayer(run, `sst_${w}h`);
    if (e) {
      lines.push(formatSstStatus(e, w));
      const fr = okVector(run, `fronts_${w}h`);
      if (fr && typeof fr.features === "number") lines.push(`${fr.features} temperature breaks.`);
      else if (state.overlays.fronts) unavailable("Temperature breaks");
      if (state.overlays.iso && !okVector(run, `isotherms_${w}h`)) unavailable("Isotherms");
      if (state.overlays.mur && !okLayer(run, "mur_bg")) unavailable("Gap fill (MUR)");
    } else {
      unavailable(`Water temp (${w} h)`, "sst");
    }
  } else if (state.layer === "chl" && state.chlMode === "pass") {
    const e = okLayer(run, "chl_pass");
    if (e) lines.push(formatPassStatus(e, Date.now()) + formatCarried(e.carried_from));
    else unavailable("Latest-pass chlorophyll", "chlpass");
  } else if (state.layer === "chl") {
    const e = okLayer(run, "chl_gapfilled");
    const ageName = chlAgeLayer(run);
    const obs = ageName ? okLayer(run, ageName) : null;
    if (e) {
      const filled =
        typeof obs?.filled_frac === "number" ? `, ${Math.round(obs.filled_frac * 100)}% gap-filled` : "";
      const how = !obs ? "" : state.overlays.mur ? " Hatched = gap-filled." : " Observed cells only (Fill gaps is off).";
      lines.push(`Daily chlorophyll for ${e.data_date ?? "?"} (Copernicus${filled})${formatCarried(e.carried_from)}.${how}`);
    } else {
      unavailable("Chlorophyll", "chl");
    }
  } else if (state.layer === "ssh") {
    const e = okLayer(run, "ssh_anom");
    if (e) {
      const m = typeof e.sla_regional_mean_m === "number" ? `${formatSigned(e.sla_regional_mean_m * 100)} cm` : "?";
      lines.push(
        `Sea height for ${e.data_date ?? "?"} (Copernicus altimetry)${formatCarried(e.carried_from)}, ` +
          `relative to the area's average (the whole area is ${m} vs. its long-term mean).`,
      );
    } else {
      unavailable("Sea height", "ssh");
    }
  }
  if (state.currents !== "off") {
    const c = okVector(run, CURRENTS_LAYER[state.currents]);
    if (c) {
      const when = c.data_time ? formatTime(new Date(c.data_time)) : "?";
      if (state.currents === "geo") {
        lines.push(`Geostrophic currents from altimetry for ${c.data_date ?? "?"}${formatCarried(c.carried_from)}.`);
      } else {
        const what = state.currents === "25h" ? `${c.window_h ?? 25} h mean to ${when}` : `hour of ${when}`;
        lines.push(`HF radar currents: ${what}${formatCarried(c.carried_from)}.`);
      }
    } else {
      unavailable("Currents", state.currents === "geo" ? "ssh" : "currents");
    }
  }
  el.status.textContent = lines.join(" · ");
  setNotice(missing.join(" "));
  const sst = state.layer === "sst";
  const chl = state.layer === "chl" && state.chlMode === "daily"; // Fill gaps: daily map only
  const has: Record<Overlay, boolean> = {
    fronts: !!okVector(run, `fronts_${w}h`),
    iso: !!okVector(run, `isotherms_${w}h`),
    mur: chl ? !!chlAgeLayer(run) : !!okLayer(run, "mur_bg"),
    fade: !!okLayer(run, `sst_${w}h_age`),
    depth: true,
    marks: true,
  };
  // Grey out what has no effect here: Fade old is SST-only; Fill gaps works on SST and chl.
  const applies: Record<Overlay, boolean> = { fronts: true, iso: true, mur: sst || chl, fade: sst, depth: true, marks: true };
  for (const k of Object.keys(has) as Overlay[]) {
    const off = !applies[k] || ((sst || (chl && k === "mur")) && !has[k]);
    el.overlays[k].parentElement!.classList.toggle("unavailable", off);
  }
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

function setChoice(choice: ScaleChoice): void {
  localStorage.setItem(`scale.${state.layer}`, serializeChoice(choice));
  syncScales(currentRun());
  updateLegend();
  draw();
}

function setScale(min: number, max: number): void {
  if (!(min < max) || (state.scales[state.layer].log && min <= 0)) {
    updateLegend(); // reject: restore the inputs
    return;
  }
  setChoice({ mode: "fixed", range: [min, max] });
}

el.collapse.addEventListener("click", () => {
  const collapsed = el.panel.classList.toggle("collapsed");
  el.collapse.title = collapsed ? "Show panel" : "Hide panel";
  el.collapse.setAttribute("aria-expanded", String(!collapsed));
});
el.details.open = localStorage.getItem("details") === "1"; // closed unless the user left it open
el.details.addEventListener("toggle", () => localStorage.setItem("details", el.details.open ? "1" : "0"));
for (const input of document.querySelectorAll<HTMLInputElement>('input[name="layer"]')) {
  input.addEventListener("change", () => {
    state.layer = input.value as LayerKey;
    void show();
  });
}
for (const input of document.querySelectorAll<HTMLInputElement>('input[name="chlmode"]')) {
  input.addEventListener("change", () => {
    state.chlMode = input.value === "pass" ? "pass" : "daily";
    localStorage.setItem("chlmode", state.chlMode);
    closePopup();
    void show();
  });
}
for (const input of document.querySelectorAll<HTMLInputElement>('input[name="window"]')) {
  input.addEventListener("change", () => {
    state.window = Number(input.value) === 72 ? 72 : 24;
    localStorage.setItem("window", String(state.window));
    closePopup();
    void show();
  });
}
function setOverlay(k: Overlay, on: boolean): void {
  state.overlays[k] = on;
  el.overlays[k].checked = on;
  localStorage.setItem(`overlay.${k}`, on ? "1" : "0");
}
for (const k of Object.keys(el.overlays) as Overlay[]) {
  el.overlays[k].addEventListener("change", () => {
    setOverlay(k, el.overlays[k].checked);
    // Depth contours and isotherms are both dark lines: one at a time.
    const other = k === "depth" ? "iso" : k === "iso" ? "depth" : null;
    const switchOff = other && state.overlays[k] && state.overlays[other] ? other : null;
    if (switchOff) setOverlay(switchOff, false);
    if (k === "depth" || k === "marks" || switchOff === "depth") showStatic();
    if (k !== "depth" || switchOff === "iso") void show(); // Landmarks on loads this run's buoy readings
  });
}
el.currents.addEventListener("change", () => {
  state.currents = parseCurrents(el.currents.value);
  localStorage.setItem("currents", state.currents);
  void show();
});
el.run.addEventListener("change", () => setRun(Number(el.run.value)));
el.older.addEventListener("click", () => setRun(state.runIndex + 1));
el.newer.addEventListener("click", () => setRun(state.runIndex - 1));
el.min.addEventListener("change", () => setScale(Number(el.min.value), Number(el.max.value)));
el.max.addEventListener("change", () => setScale(Number(el.min.value), Number(el.max.value)));
el.reset.addEventListener("click", () => {
  setChoice({ mode: "fixed", range: LAYERS[state.layer].fixedRange });
});
el.fit.addEventListener("click", () => setChoice({ mode: "fit" }));

// --- Measure (ADR-030) -------------------------------------------------------------------------------
// The ruler button switches taps from reading values to measuring: two taps (or drags of the ends)
// give the distance in NM and the true course from the eastern end (port) to the western end.
// Taps near the port or a landmark snap to it and use its name.

interface MeasurePoint extends LonLat {
  name?: string;
}

const measure = {
  on: false,
  pts: [] as MeasurePoint[],
  markers: [] as maplibregl.Marker[],
  box: document.createElement("div"),
  button: document.createElement("button"),
};

function addMeasureLayer(): void {
  map.addSource("measure", { type: "geojson", data: EMPTY });
  // On top of everything, so the line stays visible over land and labels.
  map.addLayer({ id: "measure-casing", type: "line", source: "measure", paint: { "line-color": "#ffffff", "line-width": 5, "line-opacity": 0.85 } });
  map.addLayer({ id: "measure-line", type: "line", source: "measure", paint: { "line-color": "#c2185b", "line-width": 2.5, "line-dasharray": [3, 1.5] } });
}

// Smaller than the tap-to-read tolerance: a tap meant for open water next to a bank shouldn't jump.
const MEASURE_SNAP_PX = 8;

/** The port or a visible landmark within MEASURE_SNAP_PX of `point`, else the tapped position. */
function snap(lngLat: maplibregl.LngLat, point: maplibregl.Point): MeasurePoint {
  if (map.project([home_port.lon, home_port.lat]).dist(point) <= MEASURE_SNAP_PX)
    return { lon: home_port.lon, lat: home_port.lat, name: home_port.name };
  const { x, y } = point;
  const layers = state.overlays.marks ? MARK_TAP_LAYERS.filter((id) => map.getLayer(id)) : [];
  const box: [[number, number], [number, number]] = [
    [x - MEASURE_SNAP_PX, y - MEASURE_SNAP_PX],
    [x + MEASURE_SNAP_PX, y + MEASURE_SNAP_PX],
  ];
  const f = nearest(layers.length ? map.queryRenderedFeatures(box, { layers }) : [], point);
  if (f?.geometry.type === "Point") {
    const [lon, lat] = f.geometry.coordinates as [number, number];
    const p = f.properties ?? {};
    const name = p.kind === "buoy" ? `Buoy ${p.id}` : (p.name as string | undefined);
    return { lon, lat, name };
  }
  return { lon: lngLat.lng, lat: lngLat.lat };
}

function measureTap(ev: maplibregl.MapMouseEvent): void {
  if (measure.pts.length >= 2) measure.pts = []; // a third tap starts over
  measure.pts.push(snap(ev.lngLat, ev.point));
  drawMeasure();
}

function drawMeasure(): void {
  const { pts } = measure;
  while (measure.markers.length > pts.length) measure.markers.pop()!.remove();
  pts.forEach((p, i) => {
    let m = measure.markers[i];
    if (!m) {
      const dot = document.createElement("div");
      dot.className = "measure-end";
      m = new maplibregl.Marker({ element: dot, draggable: true });
      m.on("drag", () => {
        const { lng, lat } = m.getLngLat();
        measure.pts[i] = { lon: lng, lat };
        drawMeasure();
      });
      m.on("dragend", () => {
        const ll = m.getLngLat();
        measure.pts[i] = snap(ll, map.project(ll));
        drawMeasure();
      });
      measure.markers[i] = m.setLngLat([p.lon, p.lat]).addTo(map);
    }
    m.setLngLat([p.lon, p.lat]);
  });
  const src = map.getSource<maplibregl.GeoJSONSource>("measure");
  src?.setData(
    pts.length === 2
      ? { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: pts.map((p) => [p.lon, p.lat]) } }
      : EMPTY,
  );

  const box = measure.box;
  box.replaceChildren();
  const line = (text: string, cls = "") => {
    const d = document.createElement("div");
    d.className = cls;
    d.textContent = text;
    box.append(d);
  };
  if (pts.length < 2) {
    line(pts.length ? "Now tap the destination." : "Tap the start (e.g. the port), then the destination.", "dim");
    root.dataset.measure = "";
    return;
  }
  const [from, to] = outbound(pts[0], pts[1]);
  const { nm, course } = rhumb(from, to);
  const result = `${formatNm(nm)} · ${formatCourse(course)} T`;
  line(result, "big");
  const name = (p: MeasurePoint) => p.name ?? formatLatLon(p.lat, p.lon);
  line(`${name(from)} → ${name(to)}`);
  line(`Back ${formatCourse((course + 180) % 360)} T · drag the ends to adjust`, "dim");
  root.dataset.measure = result;
}

function setMeasuring(on: boolean): void {
  measure.on = on;
  measure.pts = [];
  drawMeasure();
  measure.box.hidden = !on;
  measure.button.classList.toggle("on", on);
  measure.button.setAttribute("aria-pressed", String(on));
  map.getCanvas().style.cursor = on ? "crosshair" : "";
  // The port's popup would open on a tap meant to measure from it.
  portMarker.setPopup(on ? null : portPopup);
  if (on) {
    closePopup();
    // The compact attribution starts open on small screens and would cover the result card.
    document.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
  }
}

{
  const b = measure.button;
  b.type = "button";
  b.id = "measure-btn";
  b.title = "Measure distance and course";
  b.setAttribute("aria-label", b.title);
  b.setAttribute("aria-pressed", "false");
  b.innerHTML =
    '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M3 15.5L15.5 3 21 8.5 8.5 21z"/><path d="M7 11.5l2 2M10 8.5l2 2M13 5.5l2 2M5.5 14l1.5 1.5" stroke-linecap="round"/></g></svg>';
  b.addEventListener("click", () => setMeasuring(!measure.on));
  map.addControl(
    {
      onAdd: () => {
        const div = document.createElement("div");
        div.className = "maplibregl-ctrl maplibregl-ctrl-group";
        div.append(b);
        return div;
      },
      onRemove: () => {},
    },
    "top-right",
  );
  const box = measure.box;
  box.id = "measure";
  box.className = "measure";
  box.hidden = true;
  box.setAttribute("aria-live", "polite");
  document.body.append(box);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && measure.on) setMeasuring(false);
  });
}

// --- Tap to read -----------------------------------------------------------------------------------

let popup: maplibregl.Popup | null = null;
function closePopup(): void {
  popup?.remove();
  popup = null;
}

const TAP_TOLERANCE_PX = 14;

map.on("click", (ev) => {
  if (measure.on) return measureTap(ev);
  void readoutAt(ev.lngLat, ev.point);
});

/** Open the tap readout at a point. With `refresh`, redo the open one in place (new data) and
 * give up if the user has closed or moved it meanwhile. */
async function readoutAt(lngLat: maplibregl.LngLat, point: maplibregl.Point, refresh = false): Promise<void> {
  const before = popup;
  const run = currentRun();
  if (!run) return;
  const { lng, lat } = lngLat;
  const w = state.window;
  const chlAge = chlAgeLayer(run);
  const names = [`sst_${w}h`, `sst_${w}h_age`, `sst_${w}h_source`, "chl_gapfilled", chlAge ?? "", "mur_bg", "ssh_anom", "chl_pass"];
  const grids = await Promise.allSettled(names.map((n) => loadGrid(run, n) ?? Promise.reject(new Error("n/a"))));
  const at = (i: number) => {
    const r = grids[i];
    return r.status === "fulfilled" ? valueAt(r.value, lng, lat) : NaN;
  };
  const cover = coverAt(point);
  const [sst, age, src, chl, chlObsAge, mur, ssh, chlPass] = names.map((_, i) => (cover ? NaN : at(i)));
  const srcGrid = grids[2].status === "fulfilled" ? grids[2].value : null;
  const codes = (srcGrid?.header.codes ?? {}) as Record<string, string>;

  const { x, y } = point;
  const box: [[number, number], [number, number]] = [
    [x - TAP_TOLERANCE_PX, y - TAP_TOLERANCE_PX],
    [x + TAP_TOLERANCE_PX, y + TAP_TOLERANCE_PX],
  ];
  const near = map.getLayer("fronts") ? map.queryRenderedFeatures(box, { layers: ["fronts"] }) : [];
  const arrowLayers = CURRENT_TIERS.map((t) => t.id).filter((id) => map.getLayer(id));
  const arrows = state.currents !== "off" && arrowLayers.length ? map.queryRenderedFeatures(box, { layers: arrowLayers }) : [];
  const arrow = nearest(arrows, point);
  const markLayers = state.overlays.marks ? MARK_TAP_LAYERS.filter((id) => map.getLayer(id)) : [];
  const mark = nearest(markLayers.length ? map.queryRenderedFeatures(box, { layers: markLayers }) : [], point);

  const div = document.createElement("div");
  div.className = "readout";
  // Strings become text nodes, never HTML: much of this comes from downloaded files (ADR-039).
  const line = (...parts: (string | Node)[]) => {
    const p = document.createElement("div");
    p.append(...parts);
    div.append(p);
  };
  const span = (cls: "pos" | "big" | "dim", text: string) => {
    const s = document.createElement("span");
    s.className = cls;
    s.textContent = text;
    return s;
  };
  line(span("pos", formatLatLon(lat, lng)));
  if (mark) {
    const p = document.createElement("div");
    p.className = "mark";
    const text = formatLandmark(mark.properties ?? {});
    const href = mark.properties?.url;
    if (typeof href === "string" && href.startsWith("https://")) {
      // Buoys: the name links to the NDBC station page.
      const a = document.createElement("a");
      a.href = href;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = text;
      p.append(a);
    } else {
      p.textContent = text;
    }
    div.append(p);
    if (mark.properties?.kind === "buoy" && state.buoys) {
      const obs = state.buoys.get(String(mark.properties.id)) ?? {};
      for (const text of formatBuoyObs(obs, Date.now(), state.buoyMaxAgeH)) {
        const l = document.createElement("div");
        l.className = /^Water/.test(text) ? "" : "dim";
        l.textContent = text;
        div.append(l);
      }
    }
  }
  if (!Number.isNaN(sst)) {
    const seen = new Date(parseRunLabel(run.t).getTime() - age * 3600_000);
    const by = Number.isNaN(src) ? "" : ` by ${sourceName(codes[String(src)] ?? String(src))}`;
    line(span("big", `${cToF(sst).toFixed(1)} °F`), " ", span("dim", `(${sst.toFixed(1)} °C)`));
    line(span("dim", `seen ${formatTime(seen, false)}${by}, ${formatAgo(Date.now() - seen.getTime())}`));
  } else if (cover) {
    line(span("dim", cover === "land" ? "Land" : "Bay or lagoon: not covered"));
  } else {
    line(span("dim", `Water temp: no clear view in ${w} h`));
    if (!Number.isNaN(mur)) {
      line(span("dim", `MUR estimate ${cToF(mur).toFixed(1)} °F (smoothed analysis)`));
    }
  }
  if (near.length) line(`Break here: ${formatBreak(near[0].properties ?? {})}`);
  if (arrow) {
    const p = arrow.properties as { speed_m_s: number; dir_deg: number; hours?: number };
    const how =
      state.currents === "geo" ? "altimetry, daily" : state.currents === "25h" ? `HF radar, ${p.hours ?? "?"} h mean` : "HF radar, latest hour";
    line(`Current ${formatCurrent(p.speed_m_s, p.dir_deg)} `, span("dim", `(${how})`));
  }
  if (!Number.isNaN(ssh)) line(`Sea height ${formatSigned(ssh * 100)} cm `, span("dim", "vs. area average"));
  // One chlorophyll reading: the product on screen (ADR-033). Latest pass on that view, else daily.
  if (state.layer === "chl" && state.chlMode === "pass") {
    const pass = okLayer(run, "chl_pass");
    const t = typeof pass?.data_time === "string" ? new Date(pass.data_time) : null;
    const when = t ? formatTime(t).replace(/^\w+, /, "") : "?"; // "Dec 6, 12:41 PM"
    if (!Number.isNaN(chlPass)) line(`Chl ${formatChl(chlPass)} mg/m³ `, span("dim", `(PACE pass ${when})`));
    else if (pass && !cover) line(span("dim", `Chl: cloud here in the ${when} pass`));
  } else if (!Number.isNaN(chl)) {
    const e = okLayer(run, "chl_gapfilled");
    const lookback = chlAge ? okLayer(run, chlAge)?.lookback_days : undefined;
    const obs = formatChlObs(chlObsAge, e?.data_date as string | undefined, typeof lookback === "number" ? lookback : null);
    line(`Chl ${formatChl(chl)} mg/m³`, ...(obs ? [" ", span("dim", `(daily map, ${obs})`)] : []));
  }
  if (refresh && (popup === null || popup !== before)) return;
  closePopup();
  popup = new maplibregl.Popup({ maxWidth: "260px" }).setLngLat(lngLat).setDOMContent(div).addTo(map);
}

/** The point feature closest to the tap, in screen pixels. */
function nearest(features: maplibregl.MapGeoJSONFeature[], at: maplibregl.Point): maplibregl.MapGeoJSONFeature | null {
  let best: maplibregl.MapGeoJSONFeature | null = null;
  let bestD = Infinity;
  for (const f of features) {
    if (f.geometry.type !== "Point") continue;
    const d = map.project(f.geometry.coordinates as [number, number]).dist(at);
    if (d < bestD) [best, bestD] = [f, d];
  }
  return best;
}

// --- Start ---------------------------------------------------------------------------------------

async function start(): Promise<void> {
  let full = true;
  try {
    ({ manifest: state.manifest, full } = await fetchFirstManifest(DATA_BASE));
  } catch (e) {
    root.dataset.dataState = "error";
    console.error("manifest load failed:", e);
    setNotice(`Couldn't load the data list: ${(e as Error).message}`);
    return;
  }
  const m = state.manifest;
  if (!m.runs.length) {
    setNotice("No data published yet.");
    return;
  }
  updateBanner(m);
  fillRuns();
  await show();
  // Opened on latest.json (newest run only): now fetch the full run list (ADR-037).
  if (!full) void checkForUpdate();
}

function updateBanner(m: Manifest): void {
  const age = Date.now() - new Date(m.generated).getTime();
  el.banner.hidden = age <= STALE_MS;
  if (!el.banner.hidden) el.banner.textContent = `Data last updated ${formatAgo(age)}. The pipeline may be stalled.`;
}

// --- Live refresh (ADR-035) ------------------------------------------------------------------------
// A page left open picks up new runs without a reload: the map view, settings, the run the user
// picked and an open readout are kept. Checked when the tab comes back into view and every few
// minutes while visible (background tabs don't poll).

const REFRESH_MS = 5 * 60_000;
let lastCheck = Date.now();
let checking = false;

async function checkForUpdate(): Promise<void> {
  const old = state.manifest;
  if (checking || document.hidden || !old) return;
  checking = true;
  lastCheck = Date.now();
  try {
    const m = await fetchManifest(DATA_BASE);
    updateBanner(m);
    // Same `generated` but more runs: the full list replacing latest.json's one run (ADR-037).
    const same = m.generated === old.generated && m.runs.length === old.runs.length;
    if (same || state.manifest !== old) return;
    const { index, changed } = followRun(old, state.runIndex, m);
    state.manifest = m;
    state.runIndex = Math.max(0, Math.min(m.runs.length - 1, index));
    if (!m.runs.length) {
      el.run.replaceChildren();
      setNotice("No data published yet.");
      return;
    }
    fillRuns();
    if (!changed) return updateStatus(); // only the list moved (e.g. "newest: …" on an older run)
    await show();
    flashRun();
    const open = popup;
    if (open && !measure.on) await readoutAt(open.getLngLat(), map.project(open.getLngLat()), true);
  } catch (e) {
    console.warn("refresh failed (will retry):", e); // keep showing what we have
  } finally {
    checking = false;
  }
}

function flashRun(): void {
  el.runBox.classList.remove("updated");
  void el.runBox.offsetWidth; // restart the animation
  el.runBox.classList.add("updated");
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) void checkForUpdate();
});
setInterval(() => {
  if (Date.now() - lastCheck >= REFRESH_MS) void checkForUpdate();
}, 30_000);
// For the smoke test: check now, as if the tab had just come back into view.
(window as unknown as { tunatempRefresh?: () => Promise<void> }).tunatempRefresh = checkForUpdate;

void loadStatic().then(showStatic);

void start();
