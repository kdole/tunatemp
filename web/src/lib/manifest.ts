// manifest.json as written by pipeline/src/tunatemp/publish.py (docs/ARCHITECTURE.md §Manifest).

export interface LayerEntry {
  status: "ok" | "missing" | "carried"; // "carried" only on the entry of a failed group (chl, mur, …)
  error?: string;
  carried_from?: string; // this run's download failed; layer reused from run "<t>" (ADR-024)
  group?: string;
  grid?: string;
  header?: string;
  geojson?: string;
  units?: string;
  sources?: string[];
  data_time?: string;
  data_date?: string;
  clear_frac?: number;
  range?: [number, number];
  [key: string]: unknown;
}

export interface Run {
  t: string; // "2026-12-03T14Z"
  published: string;
  prefix: string;
  layers: Record<string, LayerEntry>;
}

export interface Manifest {
  schema: number;
  generated: string;
  region: { name: string; bbox: [number, number, number, number] };
  latest: string | null;
  runs: Run[]; // newest first
}

export async function fetchManifest(base: string): Promise<Manifest> {
  // no-cache: revalidate every time (it changes hourly; unchanged, the answer is a 304).
  const r = await fetch(new URL("manifest.json", base), { cache: "no-cache" });
  if (!r.ok) throw new Error(`HTTP ${r.status} for manifest.json`);
  return parseManifest(await r.json());
}

function parseManifest(m: Manifest): Manifest {
  if (m.schema !== 1) throw new Error(`unsupported manifest schema ${m.schema}`);
  return m;
}

declare global {
  interface Window {
    __tunatempLatest?: { url: string; response: Promise<Response | null> };
  }
}

/**
 * The manifest to open on: `latest.json`, the same manifest with only the newest run (~10 KB
 * against ~2 MB, ADR-037), started by index.html before the app bundle loaded. `full` is false
 * then, and the caller fetches the whole list later. Falls back to `manifest.json` if
 * `latest.json` is missing (a folder from an older pipeline) or fails.
 */
export async function fetchFirstManifest(base: string): Promise<{ manifest: Manifest; full: boolean }> {
  const url = new URL("latest.json", base).href;
  const early = window.__tunatempLatest;
  try {
    const r = early?.url === url ? await early.response : await fetch(url, { cache: "no-cache" });
    if (r?.ok) return { manifest: parseManifest(await r.json()), full: false };
  } catch (e) {
    console.warn("latest.json failed; loading the full manifest:", e);
  }
  return { manifest: await fetchManifest(base), full: true };
}

/** The entry for `layer` in `run` if it was produced; else null. */
export function okLayer(run: Run, layer: string): LayerEntry | null {
  const e = run.layers[layer];
  return e && e.status === "ok" && e.grid && e.header ? e : null;
}

/** The entry for a vector layer (`fronts_24h`, `isotherms_24h`) if it was produced; else null. */
export function okVector(run: Run, layer: string): LayerEntry | null {
  const e = run.layers[layer];
  return e && e.status === "ok" && e.geojson ? e : null;
}
