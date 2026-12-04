import { describe, expect, it } from "vitest";
import {
  cToF,
  formatAgo,
  formatBreak,
  formatCarried,
  formatChl,
  formatChlObs,
  formatTime,
  formatCurrent,
  formatLatLon,
  formatScenes,
  formatSigned,
  parseRunLabel,
  sourceName,
} from "./format";

describe("format", () => {
  it("converts and formats", () => {
    expect(cToF(15)).toBeCloseTo(59);
    expect(formatLatLon(37.5012, -122.4836)).toBe("37°30.07'N 122°29.02'W");
    expect(formatLatLon(37.99999, -122.0)).toBe("38°00.00'N 122°00.00'W");
    expect(formatAgo(3 * 3600_000)).toBe("3 h ago");
    expect(formatAgo(20 * 60_000)).toBe("20 min ago");
    expect(formatChl(0.234)).toBe("0.23");
    expect(parseRunLabel("2026-12-03T14Z").toISOString()).toBe("2026-12-03T14:00:00.000Z");
  });
});

describe("composite and break wording", () => {
  it("names sources", () => {
    expect(sourceName("n21")).toBe("NOAA-21");
    expect(formatScenes({ goes18: 24, n20: 1, n21: 3 })).toBe("GOES-18 24 h, NOAA-20 1 pass, NOAA-21 3 passes");
  });
  it("formats a break in °F and °F per nautical mile", () => {
    // 0.15 °C/km = 0.27 °F/km = 0.5 °F/nm
    expect(formatBreak({ dt_c: -0.8, grad_c_km: 0.15 })).toBe("1.4 °F break, 0.5 °F/nm");
    expect(formatBreak({})).toBe("temperature break");
  });
  it("formats currents in knots with a compass point", () => {
    expect(formatCurrent(0.5, 0)).toBe("1.0 kn toward N");
    expect(formatCurrent(0.25, 22)).toBe("0.5 kn toward NNE");
    expect(formatCurrent(0.1, 359)).toBe("0.2 kn toward N");
    expect(formatCurrent(1, 270)).toBe("1.9 kn toward W");
  });
  it("formats signed whole numbers", () => {
    expect(formatSigned(7.6)).toBe("+8");
    expect(formatSigned(-2.6)).toBe("−3");
    expect(formatSigned(0.4)).toBe("0");
  });
});

describe("chlorophyll observed vs. filled", () => {
  const d = (s: string) => new Date(`${s}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
  it("says when a cell was observed", () => {
    expect(formatChlObs(0, "2026-12-03", 7)).toBe(`observed ${d("2026-12-03")}`);
    expect(formatChlObs(1, "2026-12-03", 7)).toBe(`gap-filled; last observed ${d("2026-12-02")} (1 day before)`);
    expect(formatChlObs(3, "2026-12-01", 7)).toBe(`gap-filled; last observed ${d("2026-11-28")} (3 days before)`);
    expect(formatChlObs(8, "2026-12-03", 7)).toBe("gap-filled; not observed in the 7 days before");
  });
  it("handles older runs (filled flag only) and missing values", () => {
    expect(formatChlObs(1, "2026-12-03", null)).toBe("gap-filled");
    expect(formatChlObs(0, undefined, null)).toBe("observed");
    expect(formatChlObs(NaN, "2026-12-03", 7)).toBe("");
  });
});

describe("reused layers", () => {
  it("names the run a layer came from", () => {
    const when = formatTime(new Date("2026-12-04T19:00:00Z"));
    expect(formatCarried("2026-12-04T19Z")).toBe(` (from the ${when} run; this hour's download failed)`);
    expect(formatCarried("odd")).toBe(" (from the odd run; this hour's download failed)");
    expect(formatCarried(undefined)).toBe("");
  });
});
