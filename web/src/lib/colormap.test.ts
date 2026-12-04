import { describe, expect, it } from "vitest";
import { buildLut, colorize, fadeByAge, markFilled, mute, rdbu, scalePos, turbo, viridis } from "./colormap";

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
    expect(rdbu(0)).toEqual([5, 48, 97]);
    expect(rdbu(0.5)).toEqual([247, 247, 247]); // zero anomaly is white
    expect(rdbu(1)).toEqual([103, 0, 31]);
    expect(rdbu(0.05)).toEqual([19, 75, 135]); // halfway between the first two stops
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

describe("mute and fadeByAge", () => {
  it("mute blends toward grey and leaves transparent pixels alone", () => {
    const px = new Uint8ClampedArray([0, 100, 200, 255, 9, 9, 9, 0]);
    mute(px, 0.5, 200);
    expect([...px]).toEqual([100, 150, 200, 255, 9, 9, 9, 0]);
  });
  it("mute hatches every n-th diagonal when given the width", () => {
    const px = new Uint8ClampedArray(4 * 4).fill(0); // 2 × 2 black, opaque
    for (let o = 3; o < px.length; o += 4) px[o] = 255;
    mute(px, 0.5, 200, 2, 2, 1.0); // diagonals (r + c) even → full grey
    expect([px[0], px[4], px[8], px[12]]).toEqual([200, 100, 100, 200]);
  });
  it("fadeByAge lightens only pixels older than freshH, up to maxAmount at the window", () => {
    const px = new Uint8ClampedArray([0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255]);
    fadeByAge(px, new Float32Array([2, 15, 24, NaN]), 24, 6, 0.6);
    expect(px[0]).toBe(0); // fresh
    expect(Math.abs(px[4] - 255 * 0.3)).toBeLessThanOrEqual(1); // halfway between 6 h and 24 h
    expect(Math.abs(px[8] - 255 * 0.6)).toBeLessThanOrEqual(1); // window edge
    expect(px[12]).toBe(0); // unknown age
  });
});

describe("markFilled", () => {
  const opaque = () => new Uint8ClampedArray([0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255]);
  const age = new Float32Array([0, 2, NaN, 8]); // observed, filled, unknown, filled (not seen)
  it("mutes only filled pixels, hatching every n-th diagonal", () => {
    const px = markFilled(opaque(), age, 2, false, 0.5, 200, 2, 1.0);
    // 2 × 2: pixel 1 (r0 c1) is off-diagonal → 0.5; pixel 3 (r1 c1) on the diagonal → full grey.
    expect([px[0], px[4], px[8], px[12]]).toEqual([0, 100, 0, 200]);
  });
  it("hides filled pixels for an observed-only view", () => {
    const px = markFilled(opaque(), age, 2, true);
    expect([px[3], px[7], px[11], px[15]]).toEqual([255, 0, 255, 0]);
  });
});
