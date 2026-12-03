import { gzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { parseMaybeGzipJson } from "./vectors";

describe("parseMaybeGzipJson", () => {
  const obj = { type: "FeatureCollection", features: [] };
  it("reads plain JSON", async () => {
    const buf = new TextEncoder().encode(JSON.stringify(obj)).buffer;
    expect(await parseMaybeGzipJson(buf)).toEqual(obj);
  });
  it("inflates gzip", async () => {
    const gz = gzipSync(JSON.stringify(obj));
    expect(await parseMaybeGzipJson(gz.buffer.slice(gz.byteOffset, gz.byteOffset + gz.byteLength))).toEqual(obj);
  });
});
