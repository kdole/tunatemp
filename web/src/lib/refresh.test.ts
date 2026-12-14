import { describe, expect, it } from "vitest";
import type { Manifest, Run } from "./manifest";
import { followRun } from "./refresh";

const run = (t: string, published = "a"): Run => ({ t, published, prefix: `runs/${t}/${published}/`, layers: {} });
const manifest = (...runs: Run[]): Manifest => ({
  schema: 1,
  generated: "x",
  region: { name: "r", bbox: [0, 0, 1, 1] },
  latest: runs[0]?.t ?? null,
  runs,
});

describe("followRun", () => {
  const old = manifest(run("T14"), run("T13"), run("T12"));

  it("follows the latest when viewing the latest", () => {
    expect(followRun(old, 0, manifest(run("T15"), ...old.runs))).toEqual({ index: 0, changed: true });
  });

  it("reports no change when the latest run is the same", () => {
    expect(followRun(old, 0, manifest(...old.runs))).toEqual({ index: 0, changed: false });
  });

  it("treats a same-hour re-run as a change", () => {
    expect(followRun(old, 0, manifest(run("T14", "b"), run("T13")))).toEqual({ index: 0, changed: true });
  });

  it("stays on an older run the user picked, which has moved down the list", () => {
    expect(followRun(old, 1, manifest(run("T16"), run("T15"), ...old.runs))).toEqual({ index: 3, changed: false });
  });

  it("falls back to the latest when the picked run was pruned", () => {
    expect(followRun(old, 2, manifest(run("T15"), run("T14")))).toEqual({ index: 0, changed: true });
  });

  it("handles an empty new manifest", () => {
    expect(followRun(old, 0, manifest())).toEqual({ index: 0, changed: true });
  });
});
