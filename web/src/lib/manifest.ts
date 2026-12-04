// manifest.json as written by pipeline/src/tunatemp/publish.py (docs/ARCHITECTURE.md §Manifest).

export interface LayerEntry {
  status: "ok" | "missing" | "carried"; // "carried" only on group entries (chl, mur, …)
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
  // no-cache: revalidate every time (the file is small and changes hourly).
  const r = await fetch(new URL("manifest.json", base), { cache: "no-cache" });
  if (!r.ok) throw new Error(`HTTP ${r.status} for manifest.json`);
  const m = (await r.json()) as Manifest;
  if (m.schema !== 1) throw new Error(`unsupported manifest schema ${m.schema}`);
  return m;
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
