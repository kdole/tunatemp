import { describe, expect, it } from "vitest";
import { buildLut, colorize, scalePos, turbo, viridis } from "./colormap";

describe("ramps", () => {
  const near = (a: number[], b: number[], tol: number) => a.every((v, i) => Math.abs(v - b[i]) <= tol);
  it("are close to the reference colours (polynomial approximations)", () => {
    expect(near(viridis(0), [68, 1, 84], 5)).toBe(true); // #440154
    expect(near(viridis(1), [253, 231, 37], 5)).toBe(true); // #fde725
    expect(near(turbo(0.5), [164, 252, 60], 30)).toBe(true); // green-yellow middle
    const [r, g, b] = turbo(1); // dark red end
    expect(r > 100 && g < 40 && b < 40).toBe(true);
    const [r0, , b0] = turbo(0.1); // blue end
    expect(b0 > r0).toBe(true);
  });
});

describe("scalePos", () => {
  it("is linear or log, clamped", () => {
    expect(scalePos(59, { min: 52, max: 66, log: false })).toBeCloseTo(0.5);
    expect(scalePos(80, { min: 52, max: 66, log: false })).toBe(1);
    expect(scalePos(1, { min: 0.1, max: 10, log: true })).toBeCloseTo(0.5);
    expect(scalePos(NaN, { min: 0, max: 1, log: false })).toBeNaN();
  });
});

describe("colorize", () => {
  it("makes NaN transparent and colours the rest opaque", () => {
    const lut = buildLut(turbo);
    const out = colorize(new Float32Array([NaN, 0, 1]), (v) => v, { min: 0, max: 1, log: false }, lut);
    expect(out[3]).toBe(0);
    expect(Array.from(out.slice(4, 8))).toEqual([...turbo(0), 255]);
    expect(Array.from(out.slice(8, 12))).toEqual([...turbo(1), 255]);
  });
});
