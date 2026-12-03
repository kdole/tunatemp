// Vector layers (fronts, isotherms): gzip-compressed GeoJSON in the run folder. R2 serves it with
// `Content-Encoding: gzip` so the browser inflates it; a plain .gz (local folder) is inflated here.
import type { Feature } from "geojson";

export interface FeatureCollection {
  type: "FeatureCollection";
  properties?: Record<string, unknown>;
  features: Feature[];
}

export async function parseMaybeGzipJson(buf: ArrayBuffer): Promise<unknown> {
  const b = new Uint8Array(buf, 0, Math.min(2, buf.byteLength));
  let data = buf;
  if (b[0] === 0x1f && b[1] === 0x8b) {
    const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
    data = await new Response(stream).arrayBuffer();
  }
  return JSON.parse(new TextDecoder().decode(data));
}

export async function fetchGeoJSON(url: string): Promise<FeatureCollection> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status} for ${url}`);
  const fc = (await parseMaybeGzipJson(await r.arrayBuffer())) as FeatureCollection;
  if (fc?.type !== "FeatureCollection") throw new Error(`${url} is not a FeatureCollection`);
  return fc;
}
