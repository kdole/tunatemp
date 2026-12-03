// Default colour ranges by season, and the user's own range remembered per season (ADR-018).

export type Range = [number, number];

/** Month index 0..11 (UTC) of a run time like "2026-12-03T14Z"; null if unparseable. */
export function runMonth(t: string): number | null {
  const m = /^(\d{4})-(\d{2})-/.exec(t);
  if (!m) return null;
  const month = Number(m[2]) - 1;
  return month >= 0 && month < 12 ? month : null;
}

/** The configured range for the run's month (Jan..Dec list); `fallback` if the time is unknown. */
export function seasonalRange(byMonth: Range[], t: string | undefined, fallback: Range): Range {
  const month = t ? runMonth(t) : null;
  return (month != null && byMonth[month]) || fallback;
}

/** The smallest range containing both (e.g. a seasonal default and a run's own range). */
export function widen(base: Range, data: Range): Range {
  return [Math.min(base[0], data[0]), Math.max(base[1], data[1])];
}

/** What is stored in localStorage: a user-chosen range and the season it was chosen for. */
interface Saved {
  min: number;
  max: number;
  season: string;
}

export function saveRange(range: Range, season: string): string {
  return JSON.stringify({
    min: range[0],
    max: range[1],
    season,
  } satisfies Saved);
}

/**
 * The user's saved range if it was chosen for this season, else null (use the default).
 * Ranges saved by older app versions (a bare [min, max]) predate seasonal defaults: ignored.
 */
export function restoreRange(stored: string | null, season: string): Range | null {
  if (!stored) return null;
  try {
    const s = JSON.parse(stored) as Partial<Saved>;
    if (s && typeof s === "object" && !Array.isArray(s) && s.season === season) {
      if (typeof s.min === "number" && typeof s.max === "number" && s.min < s.max) {
        return [s.min, s.max];
      }
    }
  } catch {
    // corrupt entry: fall through to the default
  }
  return null;
}
