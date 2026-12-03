import { gzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { cellIndex, decodeGrid, inflateIfNeeded, mercY, valueAt, type GridHeader } from "./valuegrid";

const header = (over: Partial<GridHeader> = {}): GridHeader => ({
  format: "tunatemp-valuegrid",
  version: 1,
  width: 4,
  height: 3,
  dtype: "int16",
  byte_order: "little",
  row_order: "north-to-south",
  rows: "web-mercator",
  bbox: [-126.55, 36.2, -121.7, 40.35],
  nodata: -32768,
  scale: 0.001,
  offset: 15,
  transform: null,
  units: "degC",
  layer: "sst_24h",
  ...over,
});

function bytes(raw: number[]): ArrayBuffer {
  const b = new ArrayBuffer(raw.length * 2);
  const v = new DataView(b);
  raw.forEach((r, i) => v.setInt16(2 * i, r, true));
  return b;
}

describe("decodeGrid", () => {
  it("applies scale/offset and nodata", () => {
    const g = decodeGrid(header(), bytes([0, 1000, -32768, -1000, 0, 0, 0, 0, 0, 0, 0, 32767]));
    expect(g.values[0]).toBeCloseTo(15);
    expect(g.values[1]).toBeCloseTo(16);
    expect(g.values[2]).toBeNaN();
    expect(g.values[3]).toBeCloseTo(14);
    expect(g.values[11]).toBeCloseTo(47.767);
  });
  it("applies log10 transform", () => {
    const g = decodeGrid(header({ scale: 0.001, offset: 0, transform: "log10" }), bytes([0, 1000, -1000, ...Array(9).fill(0)]));
    expect(g.values[0]).toBeCloseTo(1);
    expect(g.values[1]).toBeCloseTo(10);
    expect(g.values[2]).toBeCloseTo(0.1);
  });
  it("rejects the wrong size", () => {
    expect(() => decodeGrid(header(), bytes([1, 2, 3]))).toThrow(/expected 24/);
  });
});

describe("inflateIfNeeded", () => {
  it("inflates plain gzip but leaves already-inflated bytes alone", async () => {
    const raw = bytes(Array.from({ length: 500 }, (_, i) => i % 37));
    const gz = gzipSync(new Uint8Array(raw));
    const out = await inflateIfNeeded(gz.buffer.slice(gz.byteOffset, gz.byteOffset + gz.byteLength), 1000);
    expect(new Uint8Array(out)).toEqual(new Uint8Array(raw));
    expect(await inflateIfNeeded(raw, 1000)).toBe(raw);
  });
});

describe("cellIndex", () => {
  const h = header({ width: 485, height: 415 });
  it("maps corners and rejects outside points", () => {
    expect(cellIndex(h, -126.549, 40.349)).toBe(0); // NW corner, row 0 = north
    expect(cellIndex(h, -121.701, 36.201)).toBe(415 * 485 - 1); // SE corner
    expect(cellIndex(h, -127, 38)).toBe(-1);
    expect(cellIndex(h, -122, 41)).toBe(-1);
  });
  it("uses Mercator rows: the bbox's mid-latitude is not the middle row", () => {
    const [, s, , n] = h.bbox;
    const midY = (mercY(n) + mercY(s)) / 2;
    const latAtMidRow = (Math.atan(Math.exp(midY / 6378137)) * 360) / Math.PI - 90;
    const row = (lat: number) => Math.floor(cellIndex(h, -124, lat) / 485);
    expect(row(latAtMidRow + 1e-6)).toBe(207);
    expect(row((n + s) / 2)).not.toBe(207);
  });
  it("valueAt reads the cell", () => {
    const g = decodeGrid(header(), bytes([1000, ...Array(11).fill(0)]));
    expect(valueAt(g, -126.5, 40.3)).toBeCloseTo(16);
    expect(valueAt(g, -130, 40.3)).toBeNaN();
  });
});
