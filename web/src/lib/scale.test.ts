import { describe, expect, it } from "vitest";
import { restoreRange, runMonth, saveRange, seasonalRange, widen, type Range } from "./scale";

const BY_MONTH: Range[] = Array.from({ length: 12 }, (_, i) => [40 + i, 60 + i]);

describe("seasonal ranges", () => {
  it("reads the month from a run time", () => {
    expect(runMonth("2026-12-03T14Z")).toBe(11);
    expect(runMonth("2025-08-17T23Z")).toBe(7);
    expect(runMonth("nonsense")).toBeNull();
  });

  it("picks the run's month, or the fallback", () => {
    expect(seasonalRange(BY_MONTH, "2025-08-17T23Z", [0, 1])).toEqual([47, 67]);
    expect(seasonalRange(BY_MONTH, undefined, [0, 1])).toEqual([0, 1]);
    expect(seasonalRange([], "2025-08-17T23Z", [0, 1])).toEqual([0, 1]);
  });
});

describe("saved ranges", () => {
  it("round-trips within the same season", () => {
    expect(restoreRange(saveRange([55, 66.5], "7"), "7")).toEqual([55, 66.5]);
  });

  it("is dropped when the season changes", () => {
    expect(restoreRange(saveRange([55, 66.5], "7"), "8")).toBeNull();
  });

  it("ignores old bare arrays, junk and inverted ranges", () => {
    expect(restoreRange("[52,66]", "7")).toBeNull();
    expect(restoreRange("{not json", "7")).toBeNull();
    expect(restoreRange(null, "7")).toBeNull();
    expect(restoreRange(saveRange([66, 55], "7"), "7")).toBeNull();
  });
});

describe("widen", () => {
  it("keeps the base when the data fits, grows it when not", () => {
    expect(widen([51, 61], [55, 60])).toEqual([51, 61]);
    expect(widen([51, 61], [57, 66])).toEqual([51, 66]);
    expect(widen([51, 61], [47.5, 59])).toEqual([47.5, 61]);
  });
});
