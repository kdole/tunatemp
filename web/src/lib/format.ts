// Display conversions (ADR-009: data is metric; the UI shows °F).

export const cToF = (c: number) => c * 1.8 + 32;
export const fToC = (f: number) => (f - 32) / 1.8;

/** 37.5012, -122.4836 → "37°30.07'N 122°29.02'W" (degrees + decimal minutes, as on a plotter). */
export function formatLatLon(lat: number, lon: number): string {
  const dm = (v: number, pos: string, neg: string) => {
    const a = Math.abs(v);
    let d = Math.floor(a);
    let m = Math.round((a - d) * 60 * 100) / 100;
    if (m >= 60) {
      d += 1;
      m = 0;
    }
    return `${d}°${m.toFixed(2).padStart(5, "0")}'${v >= 0 ? pos : neg}`;
  };
  return `${dm(lat, "N", "S")} ${dm(lon, "E", "W")}`;
}

/** "3 h ago", "45 min ago", "2 d ago". */
export function formatAgo(ms: number): string {
  const min = Math.round(ms / 60000);
  if (min < 60) return `${Math.max(min, 0)} min ago`;
  const h = Math.round(min / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} d ago`;
}

export function formatTime(d: Date, withDay = true): string {
  return d.toLocaleString(undefined, {
    weekday: withDay ? "short" : undefined,
    month: withDay ? "short" : undefined,
    day: withDay ? "numeric" : undefined,
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Run label "2026-12-03T14Z" → Date. */
export function parseRunLabel(t: string): Date {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2})Z$/.exec(t);
  if (!m) throw new Error(`bad run label ${t}`);
  return new Date(`${m[1]}T${m[2]}:00:00Z`);
}

export function formatChl(v: number): string {
  return v < 1 ? v.toFixed(2) : v < 10 ? v.toFixed(1) : v.toFixed(0);
}
