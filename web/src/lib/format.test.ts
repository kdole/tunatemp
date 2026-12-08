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
  buoyLabelTemp,
  formatBuoyObs,
  formatFathoms,
  formatLandmark,
  formatLatLon,
  formatScenes,
  formatPassStatus,
  formatSstStatus,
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
    expect(formatScenes({ goes18: 24, n20: 1, n21: 3 })).toBe(
      "GOES-18 24 hourly scenes, NOAA-20 1 pass, NOAA-21 3 passes",
    );
  });
  it("separates the composite's coverage from the newest scene's", () => {
    const e = {
      window_h: 24,
      clear_frac: 0.623,
      data_time: "2026-12-04T23:00:00Z",
      newest_source: "goes18",
      newest_clear_frac: 0.146,
      scenes: { goes18: 21, n20: 4 },
    };
    const when = formatTime(new Date(e.data_time));
    expect(formatSstStatus(e, 24)).toBe(
      `24 h composite: 62% of the sea clear. Newest scene ${when} (GOES-18, 15% clear). ` +
        "From GOES-18 21 hourly scenes, NOAA-20 4 passes.",
    );
    // Older runs: no newest-scene fields; a failed source is named.
    expect(formatSstStatus({ clear_frac: 0.3, data_time: e.data_time, source_errors: { n21: "x" } }, 72)).toBe(
      `72 h composite: 30% of the sea clear. Newest scene ${when}. From GOES-18 (missing: NOAA-21).`,
    );
  });
  it("describes the latest chlorophyll pass and a newer cloudy one", () => {
    const t = "2026-12-06T20:41:48Z";
    const now = new Date(t).getTime() + 26 * 3600_000;
    const when = formatTime(new Date(t));
    expect(formatPassStatus({ data_time: t, clear_frac: 0.128 }, now)).toBe(
      `Latest PACE satellite pass ${when} (26 h ago), 13% of the sea clear. Observed pixels only, no gap filling.`,
    );
    const skip = (viewed_frac?: number) => [{ time: "2026-12-07T19:38:05Z", clear_frac: 0, viewed_frac }];
    expect(formatPassStatus({ data_time: t, newer_skipped: skip(0.9) }, now)).toMatch(
      /\(26 h ago\)\. Observed pixels only, no gap filling\. The newer pass at .+ was clouded over\.$/,
    );
    expect(formatPassStatus({ data_time: t, newer_skipped: skip(0) }, now)).toMatch(
      /The newer pass at .+ only clipped the edge of the area \(0% of the sea in view\)\.$/,
    );
    // Runs before viewed_frac: no claim about why.
    expect(formatPassStatus({ data_time: t, newer_cloudy: skip() }, now)).toMatch(/The newer pass at .+ saw no clear water\.$/);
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

describe("landmarks", () => {
  it("formats fathoms", () => {
    expect(formatFathoms(182.88)).toBe("100 fm");
    expect(formatFathoms(62)).toBe("34 fm");
  });
  it("describes peaks, canyons, buoys and own spots", () => {
    expect(formatLandmark({ name: "Cordell Bank", kind: "bank", depth_m: 62 })).toBe("Cordell Bank, top ~34 fm");
    expect(formatLandmark({ name: "Monterey Canyon", kind: "canyon" })).toBe("Monterey Canyon");
    expect(formatLandmark({ name: "San Francisco", kind: "buoy", id: "46026", owner: "NDBC", depth_m: 53 })).toBe(
      "Buoy 46026 San Francisco",
    );
    expect(formatLandmark({ name: "The Spot", kind: "spot", note: "Albacore Aug 2025" })).toBe("The Spot. Albacore Aug 2025");
  });
});

describe("buoy readings", () => {
  const now = new Date("2026-12-06T01:00Z").getTime();
  it("formats each reading in UI units", () => {
    const lines = formatBuoyObs(
      {
        wtmp_c: 17.7,
        wtmp_t: "2026-12-06T00:00Z",
        wtmp_change_24h_c: -0.2,
        wspd_m_s: 6,
        wdir_deg: 300,
        gst_m_s: 7,
        wind_t: "2026-12-06T00:00Z",
        wvht_m: 2,
        dpd_s: 13,
        mwd_deg: 290,
        wave_t: "2026-12-05T22:50Z",
      },
      now,
    );
    expect(lines[0]).toBe("Water 63.9 °F, −0.4 °F in 24 h");
    expect(lines[1]).toBe("Wind 12 kn from WNW, gusts 14");
    expect(lines[2]).toMatch(/^Waves 6\.6 ft, 13 s from WNW \(.+\)$/); // 70 min older: own time
    expect(lines[3]).toMatch(/^Readings .+, 1 h ago$/);
    expect(buoyLabelTemp({ wtmp_c: 17.7 })).toBe("63.9°");
    expect(buoyLabelTemp({})).toBe("");
  });
  it("says when a buoy has nothing recent", () => {
    expect(formatBuoyObs({}, now)).toEqual(["No readings in the 6 h before this run"]);
  });
});
