// The map's opening view: the region fills the whole screen (no strip of map outside it).

export interface Bbox {
  lon_min: number;
  lat_min: number;
  lon_max: number;
  lat_max: number;
}

export interface Camera {
  center: [number, number]; // lon, lat
  zoom: number;
}

const TILE = 512; // MapLibre's world width in px at zoom 0

const mercX = (lon: number) => (lon + 180) / 360;
const mercY = (lat: number) => (1 - Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) / Math.PI) / 2;
const lonOf = (x: number) => x * 360 - 180;
const latOf = (y: number) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;

/**
 * The lowest zoom at which the bbox covers a `width` × `height` px viewport (CSS "cover"), so no
 * part of the screen is outside the region. On the axis that overflows, the view is centred
 * north–south, but east–west it keeps the east (coast) edge: a narrow phone sees the coast and
 * the nearer offshore water rather than the middle of the region.
 */
export function coverCamera(b: Bbox, width: number, height: number): Camera {
  const x0 = mercX(b.lon_min);
  const x1 = mercX(b.lon_max);
  const y0 = mercY(b.lat_max); // north = smaller y
  const y1 = mercY(b.lat_min);
  const w = Math.max(1, width);
  const h = Math.max(1, height);
  const scale = Math.max(w / (x1 - x0), h / (y1 - y0)); // px per world unit
  const zoom = Math.log2(scale / TILE);
  const visW = w / scale;
  const cx = x1 - visW / 2;
  const cy = (y0 + y1) / 2;
  return { center: [lonOf(cx), latOf(cy)], zoom };
}
