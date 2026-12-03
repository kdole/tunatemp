import { describe, expect, it } from "vitest";
import { effectiveRange, parseChoice, serializeChoice, type ScaleChoice } from "./scale";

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
