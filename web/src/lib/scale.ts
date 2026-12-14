// How a layer's colour range is chosen (ADR-018): fitted to each run, or a fixed range
// (Reset's default, or one the user typed). The choice is remembered in localStorage.

export type Range = [number, number];

export type ScaleChoice = { mode: "fit" } | { mode: "fixed"; range: Range };

export function serializeChoice(c: ScaleChoice): string {
  return JSON.stringify(c);
}

/** A stored choice, or `fallback` if missing, corrupt or from an older app version. */
export function parseChoice(stored: string | null, fallback: ScaleChoice): ScaleChoice {
  if (!stored) return fallback;
  try {
    const c = JSON.parse(stored) as Partial<{ mode: string; range: unknown }>;
    if (c?.mode === "fit") return { mode: "fit" };
    if (c?.mode === "fixed" && Array.isArray(c.range) && c.range.length === 2) {
      const [lo, hi] = c.range as unknown[];
      if (typeof lo === "number" && typeof hi === "number" && lo < hi) return { mode: "fixed", range: [lo, hi] };
    }
  } catch {
    // corrupt entry
  }
  return fallback;
}

/** The range to draw with: the run's fitted range in fit mode (if the run has one), else fixed. */
export function effectiveRange(c: ScaleChoice, fitted: Range | null, fixed: Range): Range {
  if (c.mode === "fixed") return c.range;
  return fitted ?? fixed;
}

/** Round `x` to `digits` significant digits, down (`floor`) or up (`ceil`). */
function roundSig(x: number, digits: number, dir: "floor" | "ceil"): number {
  if (x === 0 || !Number.isFinite(x)) return x;
  const step = 10 ** (Math.floor(Math.log10(Math.abs(x))) - digits + 1);
  const q = x / step;
  const n = Math.abs(q - Math.round(q)) < 1e-9 ? Math.round(q) : Math[dir](q); // 0.46/0.01 = 46.000…1
  return Number((n * step).toPrecision(12)); // drop float noise like 0.47000000000000003
}

/** A fitted range rounded outward to `digits` significant digits, so it never cuts off the ends. */
export function fitSignificant(lo: number, hi: number, digits = 2): Range {
  return [roundSig(lo, digits, "floor"), roundSig(hi, digits, "ceil")];
}
