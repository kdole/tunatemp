import { describe, expect, it } from "vitest";
import { coverCamera } from "./view";

const B = { lon_min: -126.55, lat_min: 36.2, lon_max: -121.7, lat_max: 40.35 };

// Visible lon/lat edges of a camera (Web Mercator, 512 px tiles).
function edges(c: { center: [number, number]; zoom: number }, w: number, h: number) {
  const s = 512 * 2 ** c.zoom;
  const x = (c.center[0] + 180) / 360;
  const y = (1 - Math.log(Math.tan(Math.PI / 4 + (c.center[1] * Math.PI) / 360)) / Math.PI) / 2;
  const lon = (xx: number) => xx * 360 - 180;
  const lat = (yy: number) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * yy))) * 180) / Math.PI;
  return { west: lon(x - w / 2 / s), east: lon(x + w / 2 / s), north: lat(y - h / 2 / s), south: lat(y + h / 2 / s) };
}

describe("coverCamera", () => {
  it("fills a tall phone screen: full height, east edge kept, west cropped", () => {
    const c = coverCamera(B, 390, 800);
    const e = edges(c, 390, 800);
    expect(e.north).toBeCloseTo(B.lat_max, 6);
    expect(e.south).toBeCloseTo(B.lat_min, 6);
    expect(e.east).toBeCloseTo(B.lon_max, 6);
    expect(e.west).toBeGreaterThan(B.lon_min);
  });

  it("fills a wide desktop screen: full width, centred north–south", () => {
    const c = coverCamera(B, 1600, 800);
    const e = edges(c, 1600, 800);
    expect(e.west).toBeCloseTo(B.lon_min, 6);
    expect(e.east).toBeCloseTo(B.lon_max, 6);
    expect(e.north).toBeLessThan(B.lat_max);
    expect(e.south).toBeGreaterThan(B.lat_min);
    expect(c.center[1]).toBeGreaterThan(B.lat_min);
    expect(c.center[1]).toBeLessThan(B.lat_max);
  });

  it("survives a zero-size container", () => {
    const c = coverCamera(B, 0, 0);
    expect(Number.isFinite(c.zoom)).toBe(true);
  });
});
