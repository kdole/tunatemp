import { describe, expect, it } from "vitest";
import { cToF, formatAgo, formatChl, formatLatLon, parseRunLabel } from "./format";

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
