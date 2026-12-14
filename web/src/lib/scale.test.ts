import { describe, expect, it } from "vitest";
import { effectiveRange, fitSignificant, parseChoice, serializeChoice, type ScaleChoice } from "./scale";

const FIT: ScaleChoice = { mode: "fit" };

describe("scale choice", () => {
  it("round-trips fit and fixed", () => {
    expect(parseChoice(serializeChoice(FIT), { mode: "fixed", range: [0, 1] })).toEqual(FIT);
    const fixed: ScaleChoice = { mode: "fixed", range: [48, 70] };
    expect(parseChoice(serializeChoice(fixed), FIT)).toEqual(fixed);
  });

  it("falls back on missing, corrupt, inverted or old-format entries", () => {
    expect(parseChoice(null, FIT)).toEqual(FIT);
    expect(parseChoice("{not json", FIT)).toEqual(FIT);
    expect(parseChoice("[52,66]", FIT)).toEqual(FIT); // Phase 2 format
    expect(parseChoice('{"min":55,"max":66,"season":"11"}', FIT)).toEqual(FIT); // seasonal format
    expect(parseChoice('{"mode":"fixed","range":[70,48]}', FIT)).toEqual(FIT);
  });

  it("uses the fitted range in fit mode, the fixed range otherwise", () => {
    expect(effectiveRange(FIT, [57, 66], [48, 70])).toEqual([57, 66]);
    expect(effectiveRange(FIT, null, [48, 70])).toEqual([48, 70]); // run without stats
    expect(effectiveRange({ mode: "fixed", range: [50, 60] }, [57, 66], [48, 70])).toEqual([50, 60]);
  });
});

describe("fitSignificant", () => {
  it("rounds outward to 2 significant digits", () => {
    expect(fitSignificant(45.3, 64.4)).toEqual([45, 65]);
    expect(fitSignificant(0.123, 2.34)).toEqual([0.12, 2.4]);
    expect(fitSignificant(0.0567, 9.91)).toEqual([0.056, 10]);
  });
  it("keeps values already at 2 significant digits", () => {
    expect(fitSignificant(0.46, 64)).toEqual([0.46, 64]);
    expect(fitSignificant(0.07, 0.29)).toEqual([0.07, 0.29]);
  });
});
