import { describe, expect, it } from "vitest";
import { formatCourse, formatNm, outbound, rhumb } from "./measure";

describe("rhumb", () => {
  it("measures north-south and east-west lines", () => {
    const n = rhumb({ lon: -123, lat: 37 }, { lon: -123, lat: 38 });
    expect(n.nm).toBeCloseTo(60.04, 2); // 1° of latitude ≈ 60 NM
    expect(n.course).toBeCloseTo(0, 6);
    const w = rhumb({ lon: -122.5, lat: 37.5 }, { lon: -123.5, lat: 37.5 });
    expect(w.nm).toBeCloseTo(60.04 * Math.cos((37.5 * Math.PI) / 180), 2);
    expect(w.course).toBeCloseTo(270, 6);
    expect(rhumb({ lon: -123.5, lat: 37.5 }, { lon: -122.5, lat: 37.5 }).course).toBeCloseTo(90, 6);
  });

  it("gives the reciprocal course back and the same distance", () => {
    const a = { lon: -122.49, lat: 37.5 }; // off Pillar Point
    const b = { lon: -123.45, lat: 37.98 }; // near Cordell Bank
    const out = rhumb(a, b);
    const back = rhumb(b, a);
    expect(back.nm).toBeCloseTo(out.nm, 9);
    expect((out.course + 180) % 360).toBeCloseTo(back.course, 6);
    expect(out.course).toBeGreaterThan(270);
    expect(out.course).toBeLessThan(360);
    expect(out.nm).toBeGreaterThan(50);
    expect(out.nm).toBeLessThan(55);
  });

  it("is zero for the same point", () => {
    expect(rhumb({ lon: -123, lat: 37 }, { lon: -123, lat: 37 }).nm).toBe(0);
  });
});

describe("outbound", () => {
  it("runs from the eastern end to the western end whatever the tap order", () => {
    const port = { lon: -122.5, lat: 37.5 };
    const spot = { lon: -123.2, lat: 37.2 };
    expect(outbound(port, spot)).toEqual([port, spot]);
    expect(outbound(spot, port)).toEqual([port, spot]);
  });
});

describe("format", () => {
  it("formats courses and distances", () => {
    expect(formatCourse(5.2)).toBe("005°");
    expect(formatCourse(359.6)).toBe("000°");
    expect(formatCourse(251.49)).toBe("251°");
    expect(formatNm(23.44)).toBe("23.4 NM");
    expect(formatNm(123.4)).toBe("123 NM");
  });
});
