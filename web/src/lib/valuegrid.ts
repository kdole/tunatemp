// Value grids (ADR-010; format in docs/ARCHITECTURE.md §Value grid format): int16 little-endian,
// row 0 = north, columns linear in longitude, rows linear in Web Mercator y between bbox edges.

export interface GridHeader {
  format: string;
  version: number;
  width: number;
  height: number;
  dtype: "int16";
  byte_order: "little";
  row_order: "north-to-south";
  rows: "web-mercator";
  bbox: [number, number, number, number]; // W, S, E, N
  nodata: number;
  scale: number;
  offset: number;
  transform: "log10" | null;
  units: string;
  layer: string;
  [key: string]: unknown;
}

export interface ValueGrid {
  header: GridHeader;
  values: Float32Array; // NaN = no data
}

const R = 6378137;

export function mercY(latDeg: number): number {
  return R * Math.log(Math.tan(Math.PI / 4 + (latDeg * Math.PI) / 360));
}

export function decodeGrid(header: GridHeader, raw: ArrayBuffer): ValueGrid {
  if (header.dtype !== "int16" || header.byte_order !== "little") {
    throw new Error(`unsupported grid encoding ${header.dtype}/${header.byte_order}`);
  }
  const n = header.width * header.height;
  if (raw.byteLength !== n * 2) {
    throw new Error(`grid ${header.layer}: ${raw.byteLength} bytes, expected ${n * 2}`);
  }
  const view = new DataView(raw);
  const values = new Float32Array(n);
  const { scale, offset, nodata } = header;
  const log = header.transform === "log10";
  for (let i = 0; i < n; i++) {
    const r = view.getInt16(2 * i, true);
    if (r === nodata) {
      values[i] = NaN;
    } else {
      const v = r * scale + offset;
      values[i] = log ? 10 ** v : v;
    }
  }
  return { header, values };
}

/** Browsers inflate `Content-Encoding: gzip` themselves; a plain gzip file (local folder,
 * misconfigured server) is inflated here. */
export async function inflateIfNeeded(buf: ArrayBuffer, expectedBytes: number): Promise<ArrayBuffer> {
  const b = new Uint8Array(buf, 0, Math.min(2, buf.byteLength));
  if (buf.byteLength === expectedBytes || b[0] !== 0x1f || b[1] !== 0x8b) return buf;
  const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).arrayBuffer();
}

/** Index into `values` of the cell containing (lon, lat), or -1 outside the grid. */
export function cellIndex(h: GridHeader, lon: number, lat: number): number {
  const [w, s, e, n] = h.bbox;
  if (!(lon >= w && lon < e && lat > s && lat <= n)) return -1;
  const col = Math.min(h.width - 1, Math.floor(((lon - w) / (e - w)) * h.width));
  const yN = mercY(n);
  const yS = mercY(s);
  const row = Math.min(h.height - 1, Math.floor(((yN - mercY(lat)) / (yN - yS)) * h.height));
  return row * h.width + col;
}

export function valueAt(g: ValueGrid, lon: number, lat: number): number {
  const i = cellIndex(g.header, lon, lat);
  return i < 0 ? NaN : g.values[i];
}

export async function fetchGrid(gridUrl: string, headerUrl: string): Promise<ValueGrid> {
  // Both requests at once: the manifest names both files, so the grid needn't wait for the header.
  const [hr, br] = await Promise.all([fetch(headerUrl), fetch(gridUrl)]);
  if (!hr.ok) throw new Error(`HTTP ${hr.status} for ${headerUrl}`);
  if (!br.ok) throw new Error(`HTTP ${br.status} for ${gridUrl}`);
  const header = (await hr.json()) as GridHeader;
  const raw = await inflateIfNeeded(await br.arrayBuffer(), header.width * header.height * 2);
  return decodeGrid(header, raw);
}
