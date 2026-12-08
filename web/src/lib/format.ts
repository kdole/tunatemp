// Display conversions (ADR-009: data is metric; the UI shows °F).

export const cToF = (c: number) => c * 1.8 + 32;
export const fToC = (f: number) => (f - 32) / 1.8;

/** 37.5012, -122.4836 → "37°30.07'N 122°29.02'W" (degrees + decimal minutes, as on a plotter). */
export function formatLatLon(lat: number, lon: number): string {
  const dm = (v: number, pos: string, neg: string) => {
    const a = Math.abs(v);
    let d = Math.floor(a);
    let m = Math.round((a - d) * 60 * 100) / 100;
    if (m >= 60) {
      d += 1;
      m = 0;
    }
    return `${d}°${m.toFixed(2).padStart(5, "0")}'${v >= 0 ? pos : neg}`;
  };
  return `${dm(lat, "N", "S")} ${dm(lon, "E", "W")}`;
}

/** "3 h ago", "45 min ago", "2 d ago". */
export function formatAgo(ms: number): string {
  const min = Math.round(ms / 60000);
  if (min < 60) return `${Math.max(min, 0)} min ago`;
  const h = Math.round(min / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} d ago`;
}

export function formatTime(d: Date, withDay = true): string {
  return d.toLocaleString(undefined, {
    weekday: withDay ? "short" : undefined,
    month: withDay ? "short" : undefined,
    day: withDay ? "numeric" : undefined,
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Run label "2026-12-03T14Z" → Date. */
export function parseRunLabel(t: string): Date {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2})Z$/.exec(t);
  if (!m) throw new Error(`bad run label ${t}`);
  return new Date(`${m[1]}T${m[2]}:00:00Z`);
}

export function formatChl(v: number): string {
  return v < 1 ? v.toFixed(2) : v < 10 ? v.toFixed(1) : v.toFixed(0);
}

/** Where a chlorophyll value came from, for the tap readout. `ageD` = days before the data day
 * (`YYYY-MM-DD`) the cell was last observed (0 = that day); `lookback` = how far the pipeline
 * looked (null for older runs, which only flag filled vs. observed). */
export function formatChlObs(ageD: number, dataDate: string | undefined, lookback: number | null): string {
  const day = (back: number) => {
    const d = new Date(`${dataDate}T00:00:00Z`);
    d.setUTCDate(d.getUTCDate() - back);
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
  };
  if (Number.isNaN(ageD)) return "";
  if (ageD === 0) return dataDate ? `observed ${day(0)}` : "observed";
  if (lookback == null) return "gap-filled";
  if (ageD > lookback) return `gap-filled; not observed in the ${lookback} days before`;
  const before = `${ageD} ${ageD === 1 ? "day" : "days"} before`;
  return dataDate ? `gap-filled; last observed ${day(ageD)} (${before})` : `gap-filled; last observed ${before}`;
}

/** " (from the Thu 2 PM run; this hour's download failed)" for a layer reused from an earlier
 * run, else "". */
export function formatCarried(carriedFrom: unknown): string {
  if (typeof carriedFrom !== "string") return "";
  let when = carriedFrom;
  try {
    when = formatTime(parseRunLabel(carriedFrom));
  } catch {
    // keep the raw label
  }
  return ` (from the ${when} run; this hour's download failed)`;
}

const SOURCE_NAMES: Record<string, string> = { goes18: "GOES-18", n20: "NOAA-20", n21: "NOAA-21" };

/** Pipeline source id ("goes18") → display name ("GOES-18"). */
export function sourceName(id: string): string {
  return SOURCE_NAMES[id] ?? id;
}

/** "GOES-18 24 hourly scenes, NOAA-20 4 passes" from a composite's `scenes` counts. */
export function formatScenes(scenes: Record<string, number>): string {
  return Object.entries(scenes)
    .map(([k, n]) =>
      k === "goes18"
        ? `${sourceName(k)} ${n} hourly ${n === 1 ? "scene" : "scenes"}`
        : `${sourceName(k)} ${n} ${n === 1 ? "pass" : "passes"}`,
    )
    .join(", ");
}

const pct = (f: number): string => `${Math.round(f * 100)}%`;

/**
 * The SST composite's status: its coverage, then the newest scene on its own (older runs lack
 * `newest_clear_frac`), then what went into it.
 * "24 h composite: 62% of the sea clear. Newest scene Fri, Dec 4, 3:00 PM (GOES-18, 15% clear).
 *  From GOES-18 21 hourly scenes, NOAA-20 4 passes."
 */
export function formatSstStatus(
  e: {
    window_h?: unknown;
    clear_frac?: number;
    data_time?: string;
    newest_source?: unknown;
    newest_clear_frac?: unknown;
    scenes?: unknown;
    source_errors?: unknown;
  },
  window: number,
): string {
  const head = `${e.window_h ?? window} h composite` + (e.clear_frac != null ? `: ${pct(e.clear_frac)} of the sea clear` : "");
  const detail = [
    typeof e.newest_source === "string" ? sourceName(e.newest_source) : "",
    typeof e.newest_clear_frac === "number" ? `${pct(e.newest_clear_frac)} clear` : "",
  ].filter(Boolean);
  const when = e.data_time ? formatTime(new Date(e.data_time)) : "?";
  const newest = `Newest scene ${when}` + (detail.length ? ` (${detail.join(", ")})` : "");
  const scenes =
    e.scenes && typeof e.scenes === "object" ? formatScenes(e.scenes as Record<string, number>) : "GOES-18";
  const failed =
    e.source_errors && typeof e.source_errors === "object"
      ? ` (missing: ${Object.keys(e.source_errors).map(sourceName).join(", ")})`
      : "";
  return `${head}. ${newest}. From ${scenes}${failed}.`;
}

/** Below this share of the sea in view, a skipped pass "clipped the edge" rather than "clouded over". */
const MISSED_VIEWED_FRAC = 0.2;

/** Status line for the latest-pass chlorophyll layer (ADR-033): when the overpass was, how old,
 * how much of the sea it saw, and any newer overpass skipped as cloudy. */
export function formatPassStatus(
  e: { data_time?: unknown; clear_frac?: unknown; newer_skipped?: unknown; newer_cloudy?: unknown },
  now: number,
): string {
  const t = typeof e.data_time === "string" ? new Date(e.data_time) : null;
  const when = t ? `${formatTime(t)} (${formatAgo(now - t.getTime())})` : "?";
  const clear = typeof e.clear_frac === "number" ? `, ${pct(e.clear_frac)} of the sea clear` : "";
  let s = `Latest PACE satellite pass ${when}${clear}. Observed pixels only, no gap filling.`;
  // `newer_skipped` (with how much of the sea the pass viewed at all); runs from before
  // 2026-12-08 have `newer_cloudy`, which couldn't tell cloud from a pass that missed the area.
  const skipped = Array.isArray(e.newer_skipped) ? e.newer_skipped : Array.isArray(e.newer_cloudy) ? e.newer_cloudy : [];
  if (skipped.length) {
    const newest = skipped[0] as { time?: unknown; viewed_frac?: unknown };
    const nt = typeof newest.time === "string" ? formatTime(new Date(newest.time)) : "?";
    const v = newest.viewed_frac;
    if (typeof v === "number" && v < MISSED_VIEWED_FRAC) {
      s += ` The newer pass at ${nt} only clipped the edge of the area (${pct(v)} of the sea in view).`;
    } else if (typeof v === "number") {
      s += ` The newer pass at ${nt} was clouded over.`;
    } else {
      s += ` The newer pass at ${nt} saw no clear water.`;
    }
  }
  return s;
}

const KM_PER_NM = 1.852;

/** A temperature break's size for the tap readout: "1.4 °F break, 0.6 °F/nm". */
export function formatBreak(p: { dt_c?: number | null; grad_c_km?: number | null }): string {
  const parts: string[] = [];
  if (typeof p.dt_c === "number") parts.push(`${(Math.abs(p.dt_c) * 1.8).toFixed(1)} °F break`);
  if (typeof p.grad_c_km === "number") parts.push(`${(p.grad_c_km * 1.8 * KM_PER_NM).toFixed(1)} °F/nm`);
  return parts.join(", ") || "temperature break";
}

export const KNOTS_PER_M_S = 3600 / 1852;
const COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];

/** A surface current for the tap readout: "0.8 kn toward NNE" (dir = where the water goes). */
export function formatCurrent(speedMs: number, dirDeg: number): string {
  const point = COMPASS[Math.round((((dirDeg % 360) + 360) % 360) / 22.5) % 16];
  return `${(speedMs * KNOTS_PER_M_S).toFixed(1)} kn toward ${point}`;
}

/** "+8", "−3", "0": whole numbers with an explicit sign (true minus). */
export function formatSigned(v: number): string {
  const r = Math.round(v);
  return r > 0 ? `+${r}` : r < 0 ? `−${-r}` : "0";
}

const M_PER_FATHOM = 1.8288;

/** Depth in metres → "34 fm" (fathoms, as on charts and plotters). */
export function formatFathoms(m: number): string {
  return `${Math.round(m / M_PER_FATHOM)} fm`;
}

export interface LandmarkProps {
  name?: string;
  kind?: string;
  depth_m?: number;
  id?: string;
  owner?: string;
  note?: string;
}

/** One-line description of a landmark (ADR-028): "Cordell Bank, top ~34 fm",
 * "Buoy 46026 San Francisco" (the tap readout links it to the station page), "Monterey Canyon". Depths are from ETOPO 2022
 * (~450 m cells), so a bank's real top can be shallower: hence the "~". */
export function formatLandmark(p: LandmarkProps): string {
  const d = typeof p.depth_m === "number" ? p.depth_m : null;
  if (p.kind === "buoy") return `Buoy ${p.id ?? ""} ${p.name ?? ""}`.replace(/ {2,}/g, " ").trim();
  const top = d != null ? `, top ~${formatFathoms(d)}` : "";
  return `${p.name ?? "?"}${top}${p.note ? `. ${p.note}` : ""}`;
}

const FT_PER_M = 3.28084;
const compass = (deg: number) => COMPASS[Math.round((((deg % 360) + 360) % 360) / 22.5) % 16];

export interface BuoyObs {
  wtmp_c?: number;
  wtmp_t?: string;
  wtmp_change_24h_c?: number;
  wspd_m_s?: number;
  wdir_deg?: number;
  gst_m_s?: number;
  wind_t?: string;
  wvht_m?: number;
  dpd_s?: number;
  mwd_deg?: number;
  wave_t?: string;
  atmp_c?: number;
  atmp_t?: string;
}

/** Water temp for a buoy's map label: "64.0°", or "" without one. */
export function buoyLabelTemp(p: BuoyObs): string {
  return typeof p.wtmp_c === "number" ? `${cToF(p.wtmp_c).toFixed(1)}°` : "";
}

/**
 * Live buoy readings for the tap readout (ADR-029), one line each:
 *   "Water 64.0 °F, +0.4 °F in 24 h"
 *   "Wind 12 kn from NW, gusts 14"
 *   "Waves 6.6 ft, 13 s from WNW"
 *   "Air 60.1 °F"
 *   "Readings 4:00 PM, 1 h ago"
 * A reading an hour or more older than the newest gets its own "(2:10 PM)". Directions are where
 * the wind and waves come *from*, as reported. `maxAgeH`: for the "no readings" line.
 */
export function formatBuoyObs(p: BuoyObs, now: number, maxAgeH = 6): string[] {
  const times = [p.wtmp_t, p.wind_t, p.wave_t, p.atmp_t].filter((t): t is string => !!t).map((t) => new Date(t).getTime());
  if (!times.length) return [`No readings in the ${maxAgeH} h before this run`];
  const newest = Math.max(...times);
  const when = (t?: string) => {
    if (!t) return "";
    const ms = new Date(t).getTime();
    return newest - ms >= 3600_000 ? ` (${formatTime(new Date(ms), false)})` : "";
  };
  const lines: string[] = [];
  if (typeof p.wtmp_c === "number") {
    const d = p.wtmp_change_24h_c;
    const change = typeof d === "number" ? `, ${d * 1.8 >= 0.05 ? "+" : d * 1.8 <= -0.05 ? "−" : "±"}${Math.abs(d * 1.8).toFixed(1)} °F in 24 h` : "";
    lines.push(`Water ${cToF(p.wtmp_c).toFixed(1)} °F${change}${when(p.wtmp_t)}`);
  }
  if (typeof p.wspd_m_s === "number") {
    const from = typeof p.wdir_deg === "number" ? ` from ${compass(p.wdir_deg)}` : "";
    const gust = typeof p.gst_m_s === "number" ? `, gusts ${Math.round(p.gst_m_s * KNOTS_PER_M_S)}` : "";
    lines.push(`Wind ${Math.round(p.wspd_m_s * KNOTS_PER_M_S)} kn${from}${gust}${when(p.wind_t)}`);
  }
  if (typeof p.wvht_m === "number") {
    const per = typeof p.dpd_s === "number" ? `, ${Math.round(p.dpd_s)} s` : "";
    const from = typeof p.mwd_deg === "number" ? ` from ${compass(p.mwd_deg)}` : "";
    lines.push(`Waves ${(p.wvht_m * FT_PER_M).toFixed(1)} ft${per}${from}${when(p.wave_t)}`);
  }
  if (typeof p.atmp_c === "number") lines.push(`Air ${cToF(p.atmp_c).toFixed(1)} °F${when(p.atmp_t)}`);
  lines.push(`Readings ${formatTime(new Date(newest), false)}, ${formatAgo(now - newest)}`);
  return lines;
}
