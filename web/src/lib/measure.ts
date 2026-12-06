/**
 * Distance and heading between two points along the rhumb line (constant compass course, ADR-030).
 * A straight line on the Web-Mercator map is a rhumb line, so the drawn line is the course
 * steered. Over this region's distances (< ~250 NM) it is < 0.1 % longer than the great circle.
 */

export interface LonLat {
  lon: number;
  lat: number;
}

const EARTH_RADIUS_M = 6_371_008.8; // IUGG mean radius
const METERS_PER_NM = 1852;
const rad = (d: number) => (d * Math.PI) / 180;
const deg = (r: number) => (r * 180) / Math.PI;

/** Rhumb-line distance (NM) and true course (degrees 0–360) from `a` to `b`. */
export function rhumb(a: LonLat, b: LonLat): { nm: number; course: number } {
  const φ1 = rad(a.lat);
  const φ2 = rad(b.lat);
  const dφ = φ2 - φ1;
  let dλ = rad(b.lon - a.lon);
  if (Math.abs(dλ) > Math.PI) dλ -= Math.sign(dλ) * 2 * Math.PI; // shorter way round
  const dψ = Math.log(Math.tan(Math.PI / 4 + φ2 / 2) / Math.tan(Math.PI / 4 + φ1 / 2));
  const q = Math.abs(dψ) > 1e-12 ? dφ / dψ : Math.cos(φ1); // E-W lines: dψ → 0
  const m = Math.hypot(dφ, q * dλ) * EARTH_RADIUS_M;
  const course = (deg(Math.atan2(dλ, dψ)) + 360) % 360;
  return { nm: m / METERS_PER_NM, course };
}

/**
 * The two ends in trip order: from the eastern end (port) out to the western end (destination),
 * whichever was tapped first, since on this coast you run west to the fishing.
 */
export function outbound<T extends LonLat>(p: T, q: T): [from: T, to: T] {
  return p.lon >= q.lon ? [p, q] : [q, p];
}

/** "045°" — three digits, as courses are read. 359.6 rounds to 000. */
export function formatCourse(c: number): string {
  const r = Math.round(c) % 360;
  return `${String(r).padStart(3, "0")}°`;
}

/** "23.4 NM" below 100 NM, "123 NM" above. */
export function formatNm(nm: number): string {
  return nm < 100 ? `${nm.toFixed(1)} NM` : `${Math.round(nm)} NM`;
}
