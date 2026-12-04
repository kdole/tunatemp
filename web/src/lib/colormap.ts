// Colour ramps and grid colouring. Values outside the chosen range take the end colours.

export type RGB = [number, number, number];
export type Ramp = (t: number) => RGB;

const clamp01 = (x: number) => (x < 0 ? 0 : x > 1 ? 1 : x);
const to255 = (r: number, g: number, b: number): RGB => [
  Math.round(255 * clamp01(r)),
  Math.round(255 * clamp01(g)),
  Math.round(255 * clamp01(b)),
];

/** Google "Turbo" (polynomial approximation, Mikhailov 2019). Used for SST. */
export const turbo: Ramp = (t) => {
  const x = clamp01(t);
  const x2 = x * x;
  const x3 = x2 * x;
  const x4 = x2 * x2;
  const x5 = x4 * x;
  return to255(
    0.13572138 + 4.6153926 * x - 42.66032258 * x2 + 132.13108234 * x3 - 152.94239396 * x4 + 59.28637943 * x5,
    0.09140261 + 2.19418839 * x + 4.84296658 * x2 - 14.18503333 * x3 + 4.27729857 * x4 + 2.82956604 * x5,
    0.1066733 + 12.64194608 * x - 60.58204836 * x2 + 110.36276771 * x3 - 89.90310912 * x4 + 27.34824973 * x5,
  );
};

/** Matplotlib "viridis" (polynomial approximation). Used for chlorophyll. */
export const viridis: Ramp = (t) => {
  const x = clamp01(t);
  const c = [
    [0.2777273272234177, 0.005407344544966578, 0.3340998053353061],
    [0.1050930431085774, 1.404613529898575, 1.384590162594685],
    [-0.3308618287255563, 0.214847559468213, 0.09509516302823659],
    [-4.634230498983486, -5.799100973351585, -19.33244095627987],
    [6.228269936347081, 14.17993336680509, 56.69055260068105],
    [4.776384997670288, -13.74514537774601, -65.35303263337234],
    [-5.435455855934631, 4.645852612178535, 26.3124352495832],
  ];
  const ch = (k: number) => c.reduceRight((acc, row) => acc * x + row[k], 0);
  return to255(ch(0), ch(1), ch(2));
};

/** Piecewise-linear ramp through evenly spaced colour stops. */
function stops(colors: RGB[]): Ramp {
  return (t) => {
    const x = clamp01(t) * (colors.length - 1);
    const i = Math.min(Math.floor(x), colors.length - 2);
    const f = x - i;
    const [a, b] = [colors[i], colors[i + 1]];
    return [0, 1, 2].map((k) => Math.round(a[k] + (b[k] - a[k]) * f)) as RGB;
  };
}

/** ColorBrewer RdBu, reversed (blue low, white middle, red high). Used for sea height. */
export const rdbu: Ramp = stops([
  [5, 48, 97],
  [33, 102, 172],
  [67, 147, 195],
  [146, 197, 222],
  [209, 229, 240],
  [247, 247, 247],
  [253, 219, 199],
  [244, 165, 130],
  [214, 96, 77],
  [178, 24, 43],
  [103, 0, 31],
]);

export interface Scale {
  min: number; // display units (°F, mg/m³)
  max: number;
  log: boolean;
}

/** Map a display-unit value to 0..1 on the scale (clamped). NaN stays NaN. */
export function scalePos(v: number, s: Scale): number {
  if (Number.isNaN(v)) return NaN;
  const t = s.log
    ? (Math.log10(Math.max(v, 1e-12)) - Math.log10(s.min)) / (Math.log10(s.max) - Math.log10(s.min))
    : (v - s.min) / (s.max - s.min);
  return clamp01(t);
}

export function buildLut(ramp: Ramp, n = 256): Uint8ClampedArray {
  const lut = new Uint8ClampedArray(n * 3);
  for (let i = 0; i < n; i++) lut.set(ramp(i / (n - 1)), i * 3);
  return lut;
}

/** Colour `values` (stored units) into RGBA. `toDisplay` converts stored → display units. */
export function colorize(
  values: Float32Array,
  toDisplay: (v: number) => number,
  scale: Scale,
  lut: Uint8ClampedArray,
  out: Uint8ClampedArray = new Uint8ClampedArray(values.length * 4),
): Uint8ClampedArray {
  const n = lut.length / 3;
  for (let i = 0; i < values.length; i++) {
    const t = scalePos(toDisplay(values[i]), scale);
    const o = i * 4;
    if (Number.isNaN(t)) {
      out[o + 3] = 0;
      continue;
    }
    const k = Math.round(t * (n - 1)) * 3;
    out[o] = lut[k];
    out[o + 1] = lut[k + 1];
    out[o + 2] = lut[k + 2];
    out[o + 3] = 255;
  }
  return out;
}

/** Mute already-coloured RGBA in place: blend toward a light grey so a background layer (MUR)
 * reads as "filler", clearly different from observed water. With `width` > 0, every
 * `stripeEvery`-th diagonal gets `stripeAmount` instead, so the fill also looks hatched. */
export function mute(
  rgba: Uint8ClampedArray,
  amount = 0.6,
  grey = 225,
  width = 0,
  stripeEvery = 6,
  stripeAmount = 0.85,
): Uint8ClampedArray {
  for (let i = 0, o = 0; o < rgba.length; i++, o += 4) {
    if (rgba[o + 3] === 0) continue;
    const stripe = width > 0 && ((i % width) + Math.floor(i / width)) % stripeEvery === 0;
    const a = stripe ? stripeAmount : amount;
    for (let k = 0; k < 3; k++) rgba[o + k] = rgba[o + k] * (1 - a) + grey * a;
  }
  return rgba;
}

/** Chlorophyll: mark gap-filled pixels (`obsAge > 0`, days since last observed) with the same
 * muted hatching as the SST gap fill, or make them transparent when `hide` (observed only). */
export function markFilled(
  rgba: Uint8ClampedArray,
  obsAge: Float32Array,
  width: number,
  hide = false,
  amount = 0.6,
  grey = 225,
  stripeEvery = 6,
  stripeAmount = 0.85,
): Uint8ClampedArray {
  for (let i = 0; i < obsAge.length; i++) {
    const o = i * 4;
    if (rgba[o + 3] === 0 || !(obsAge[i] > 0)) continue;
    if (hide) {
      rgba[o + 3] = 0;
      continue;
    }
    const stripe = ((i % width) + Math.floor(i / width)) % stripeEvery === 0;
    const a = stripe ? stripeAmount : amount;
    for (let k = 0; k < 3; k++) rgba[o + k] = rgba[o + k] * (1 - a) + grey * a;
  }
  return rgba;
}

/** Lighten pixels by how old they are: none up to `freshH`, then rising to `maxAmount` at
 * `windowH` (the oldest a pixel in the composite can be). NaN age leaves the pixel alone. */
export function fadeByAge(
  rgba: Uint8ClampedArray,
  ageH: Float32Array,
  windowH: number,
  freshH = 6,
  maxAmount = 0.6,
): Uint8ClampedArray {
  const span = Math.max(windowH - freshH, 1e-6);
  for (let i = 0; i < ageH.length; i++) {
    const o = i * 4;
    const a = ageH[i];
    if (rgba[o + 3] === 0 || !(a > freshH)) continue;
    const f = maxAmount * clamp01((a - freshH) / span);
    for (let k = 0; k < 3; k++) rgba[o + k] = rgba[o + k] * (1 - f) + 255 * f;
  }
  return rgba;
}
