/**
 * The swirling aura drawing (#5231, #5642), ported from the approved demos. The constants and
 * the arithmetic are the demos', so the look the maintainer approved is the look that ships.
 *
 * An aura is one mass of any number of colours. The first colour is the ground; each later one
 * has a twisted cloud of noise of its own, and the top of that cloud is painted in it, cut so
 * that it covers its share of the disc however the noise falls. A kindled colour spreads,
 * brightens and burns past the edge. Soulfray wears the edge away, tears rips into it, breaks
 * it into drifting pieces and at last thins those to threads.
 *
 * `drawAura` also remembers which colour it put at each pixel, and `colorAt` reads that back:
 * a name found at a point is the colour drawn there.
 */

/** A colour as OKLab's lightness, a and b, where the eye mixes them. */
export type Oklab = [number, number, number];
export type Rgb = [number, number, number];

/** The neutral grey: the colour a resonance starts with, and the aura's for an unreadable one. */
export const NEUTRAL_HEX = '#8C8C8C';

/** The most damage there is a drawing for; a Soulfray stage past it draws the same. */
export const MOST_DAMAGE = 5;

/** One colour of an aura, before it is worked out. */
export interface AuraColorInput {
  hex: string;
  /** Its share of the aura, on any scale; only the proportions matter. */
  share: number;
  /** How strongly it is kindled, from 0 (not) to 1 (as strongly as it goes). */
  glow?: number;
}

/** One colour as the drawing uses it. */
export interface AuraPaint {
  /** The part of the disc it covers, 0 to 1. */
  cover: number;
  /** How strongly it is kindled, on the demo's 0 to 3. */
  heat: number;
  rgb: Rgb;
  /** What a kindled colour burns toward. */
  hot: Rgb;
  /** A lighter stand-in, for a rim and a glow that show against the night plate. */
  lift: Rgb;
}

/** What one aura looks like. The first paint is the ground the others are painted on. */
export interface AuraSpec {
  paints: readonly AuraPaint[];
  /** How far Soulfray has gone, 0 (whole) to `MOST_DAMAGE`. */
  damage: number;
  /** An unsettled aura churns and its edge wavers. */
  unsettled: boolean;
  /** `AuraLight` is laid around the disc, so the canvas adds no light of its own at the edge. */
  lit?: boolean;
}

/** The wide light around character creation's aura, which nobody's kindling burns into. */
export interface AuraLight {
  bloom: string;
  rimBorderColor: string;
  rimBoxShadow: string;
  rimOpacity: number;
}

/** Radius of the disc, as a fraction of half the canvas: room is left for flares and pieces. */
const DISC = 0.55;
/** Radius inside which the twisted clouds are sampled. */
const CLOUD = 0.7;
const BINS = 256;
/** How much of the rest of the aura a kindled colour takes, by heat 0 to 3. */
const SPREAD = [0, 0.08, 0.2, 0.36];
/** Where each broken piece sits. */
const PIECES: readonly (readonly [number, number])[] = [
  [0, -0.05],
  [0.3, -0.3],
  [-0.32, -0.26],
  [0.42, 0.1],
  [-0.42, 0.12],
  [0.2, 0.36],
  [-0.18, 0.4],
  [0.02, -0.46],
  [0.12, 0.08],
];
/** The angle each rip runs in at, and how far in it gets, 0 to 1. */
const RIPS: readonly (readonly [number, number])[] = [
  0.35, 1.5, 2.55, 3.6, 4.55, 5.6, 0.95, 3.05,
].map((angle, i) => [angle, 0.55 + (0.45 * ((i * 37) % 10)) / 10] as const);
const TURN = Math.PI * 2;
/** The bright lip along a rip. */
const LIP: Rgb = [255, 238, 214];

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v));
}

function smooth(lo: number, hi: number, v: number): number {
  const t = clamp((v - lo) / (hi - lo), 0, 1);
  return t * t * (3 - 2 * t);
}

/** Linear light to the 0..255 sRGB channel. */
function gamma(x: number): number {
  const v = clamp(x, 0, 1);
  return 255 * (v <= 0.0031308 ? 12.92 * v : 1.055 * Math.pow(v, 1 / 2.4) - 0.055);
}

/** The 0..1 sRGB channel to linear light. */
function linear(x: number): number {
  return x <= 0.04045 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
}

/** OKLab to sRGB channels in 0..255. */
export function oklabToRgb([L, A, B]: Oklab): Rgb {
  const l = Math.pow(L + 0.3963377774 * A + 0.2158037573 * B, 3);
  const m = Math.pow(L - 0.1055613458 * A - 0.0638541728 * B, 3);
  const s = Math.pow(L - 0.0894841775 * A - 1.291485548 * B, 3);
  return [
    gamma(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
    gamma(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
    gamma(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s),
  ];
}

/** `#RRGGBB` to OKLab: sRGB, linear light, LMS, then lightness, a and b. */
export function hexToOklab(hex: string): Oklab {
  const match = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  if (!match) {
    throw new RangeError(`Not a #RRGGBB colour: ${hex}`);
  }
  const [r, g, b] = [match[1], match[2], match[3]].map((p) => linear(parseInt(p, 16) / 255));
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

function parseOrNeutral(hex: string): Oklab {
  try {
    return hexToOklab(hex);
  } catch {
    return hexToOklab(NEUTRAL_HEX);
  }
}

/** The part of the rest of the aura a colour takes at this heat. */
function spread(heat: number): number {
  const step = Math.min(SPREAD.length - 2, Math.floor(heat));
  return SPREAD[step] + (SPREAD[step + 1] - SPREAD[step]) * (heat - step);
}

/**
 * The part of the disc each colour covers. A kindled colour takes more than its share and the
 * calm ones give way in proportion, though together they keep at least a third of theirs, so
 * no colour that was in the aura leaves it.
 */
function covers(shares: number[], heats: number[]): number[] {
  const grown = shares.map((share, i) =>
    heats[i] > 0 ? share + (1 - share) * spread(heats[i]) : 0
  );
  const claimed = grown.reduce((sum, part) => sum + part, 0);
  const calm = shares.reduce((sum, share, i) => sum + (heats[i] > 0 ? 0 : share), 0);
  if (claimed === 0) return shares;
  const kindled = calm === 0 ? 1 : Math.min(claimed, 1 - calm / 3);
  return shares.map((share, i) =>
    heats[i] > 0 ? (grown[i] / claimed) * kindled : (share / calm) * (1 - kindled)
  );
}

/** What a colour burns toward and the lighter colour its rim shows. A dark one keeps its dark. */
function litColors([L, A, B]: Oklab): { hot: Rgb; lift: Rgb } {
  return L < 0.4
    ? {
        hot: oklabToRgb([L + 0.1, A * 1.5, B * 1.5]),
        lift: oklabToRgb([0.5, A * 1.9, B * 1.9]),
      }
    : {
        hot: oklabToRgb([Math.max(L + 0.16, 0.7), A * 1.25, B * 1.25]),
        lift: oklabToRgb([Math.max(L, 0.66), A * 1.35, B * 1.35]),
      };
}

/** The colours worked out for drawing, in the order given. */
export function auraPaints(colors: readonly AuraColorInput[]): AuraPaint[] {
  const whole = colors.reduce((sum, color) => sum + color.share, 0);
  const heats = colors.map((color) => clamp(color.glow ?? 0, 0, 1) * 3);
  const parts = covers(
    colors.map((color) => (whole > 0 ? color.share / whole : 0)),
    heats
  );
  return colors.map((color, i) => {
    const lab = parseOrNeutral(color.hex);
    return { cover: parts[i], heat: heats[i], rgb: oklabToRgb(lab), ...litColors(lab) };
  });
}

/** A CSS `oklab()` colour with an alpha. */
function oklabCss([L, A, B]: Oklab, alpha: number): string {
  return `oklab(${L.toFixed(3)} ${A.toFixed(3)} ${B.toFixed(3)} / ${clamp(alpha, 0, 1).toFixed(2)})`;
}

/** The rim a dark aura shows against the night plate: its own hue, never dimmer than this. */
function rimColor([L, A, B]: Oklab): Oklab {
  const chroma = Math.hypot(A, B);
  const lifted = chroma > 0 ? Math.max(chroma, 0.11) / chroma : 1;
  return [Math.max(L, 0.64), A * lifted, B * lifted];
}

/**
 * The light of the #5231 demo: the brightest colour blooms outward, and a rim in the darkest
 * colour's hue shows as the whole aura darkens.
 */
export function auraLight(colors: readonly AuraColorInput[]): AuraLight {
  const whole = colors.reduce((sum, color) => sum + color.share, 0);
  const parts = colors.map((color) => {
    const lab = parseOrNeutral(color.hex);
    const share = whole > 0 ? color.share / whole : 0;
    return { lab, share, blooms: clamp((lab[0] - 0.3) * 1.15, 0, 0.85) * Math.sqrt(share) };
  });
  const [first] = parts;
  const brightest = parts.reduce((best, part) => (part.blooms > best.blooms ? part : best), first);
  const darkest = parts.reduce((least, part) => (part.lab[0] < least.lab[0] ? part : least), first);
  const lightness = parts.reduce((sum, part) => sum + part.lab[0] * part.share, 0);
  const rim = rimColor(darkest.lab);
  return {
    bloom: `radial-gradient(circle closest-side, ${oklabCss(brightest.lab, brightest.blooms)} 55%, transparent 100%)`,
    rimBorderColor: oklabCss(rim, 1),
    rimBoxShadow: `0 0 1rem ${oklabCss(rim, 0.9)}, inset 0 0 0.5rem ${oklabCss(rim, 0.5)}`,
    rimOpacity: Number(clamp((0.5 - lightness) / 0.28, 0, 1).toFixed(2)),
  };
}

/** The permutation table every noise lookup reads, shuffled from a fixed seed. */
const PERM: Uint8Array = (() => {
  const perm = new Uint8Array(512);
  let seed = 20261120;
  for (let i = 0; i < 256; i++) perm[i] = i;
  for (let i = 255; i > 0; i--) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    const j = seed % (i + 1);
    const t = perm[i];
    perm[i] = perm[j];
    perm[j] = t;
  }
  for (let i = 0; i < 256; i++) perm[i + 256] = perm[i];
  return perm;
})();

/** Smooth value noise in 0..1. */
export function noise(x: number, y: number): number {
  const xi = Math.floor(x);
  const yi = Math.floor(y);
  const xf = x - xi;
  const yf = y - yi;
  const u = xf * xf * (3 - 2 * xf);
  const v = yf * yf * (3 - 2 * yf);
  const X = xi & 255;
  const Y = yi & 255;
  const a = PERM[PERM[X] + Y];
  const b = PERM[PERM[X + 1] + Y];
  const c = PERM[PERM[X] + Y + 1];
  const d = PERM[PERM[X + 1] + Y + 1];
  const top = a + (b - a) * u;
  return (top + (c + (d - c) * u - top) * v) / 255;
}

/** Four octaves of noise in 0..1. */
export function cloud(x: number, y: number): number {
  return (
    (noise(x, y) * 0.5 +
      noise(x * 2.03 + 31, y * 2.03 + 7) * 0.25 +
      noise(x * 4.1 + 5, y * 4.1 + 53) * 0.125 +
      noise(x * 8.2 + 71, y * 8.2 + 19) * 0.0625) /
    0.9375
  );
}

/**
 * The cloud value above which `need` of the first `count` spots sit. `spots` holds pixel
 * indices into `values`. The cut is read off a 256-bin histogram and interpolated inside its
 * bin, so a colour covers its part to within a pixel or two.
 */
export function shareCut(
  values: Float32Array,
  spots: Int32Array,
  count: number,
  need: number
): number {
  const hist = new Uint32Array(BINS);
  for (let i = 0; i < count; i++) {
    hist[Math.min(BINS - 1, Math.floor(values[spots[i]] * BINS))]++;
  }
  let seen = 0;
  let bin = BINS - 1;
  while (bin > 0 && seen + hist[bin] < need) {
    seen += hist[bin];
    bin--;
  }
  return (bin + 1 - (need - seen) / Math.max(1, hist[bin])) / BINS;
}

/** What one canvas keeps from frame to frame. */
interface AuraBuffers {
  size: number;
  ctx: CanvasRenderingContext2D;
  img: ImageData;
  /** Each later colour's cloud value per pixel. */
  clouds: Float32Array[];
  /** Where each pixel reads the noise. */
  u: Float32Array;
  v: Float32Array;
  /** The pixels of the disc the cuts have not claimed yet. */
  spots: Int32Array;
  /** The broken piece each pixel belongs to, -1 for none. */
  piece: Int8Array;
  /** The colour drawn at each pixel, counted from 1; 0 for none. */
  who: Uint8Array;
}

const BUFFERS = new WeakMap<HTMLCanvasElement, AuraBuffers>();

/** A pixel's place on the canvas, from -1 to 1 across it. */
function across(pixel: number, size: number): number {
  return ((pixel + 0.5) / size) * 2 - 1;
}

/** The broken piece nearest this place, its border bent by a little noise. */
function nearestPiece(nx: number, ny: number): number {
  if (nx * nx + ny * ny > 0.75 * 0.75) return -1;
  const wx = nx + 0.09 * (noise(nx * 5 + 3, ny * 5 + 8) - 0.5);
  const wy = ny + 0.09 * (noise(nx * 5 + 40, ny * 5 + 21) - 0.5);
  let best = Infinity;
  let nearest = -1;
  PIECES.forEach(([px, py], i) => {
    const away = (wx - px) ** 2 + (wy - py) ** 2;
    if (away < best) {
      best = away;
      nearest = i;
    }
  });
  return nearest;
}

function buffersFor(canvas: HTMLCanvasElement): AuraBuffers | null {
  const size = canvas.width;
  const held = BUFFERS.get(canvas);
  if (held?.size === size) return held;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  const count = size * size;
  const piece = new Int8Array(count);
  for (let i = 0; i < count; i++) {
    piece[i] = nearestPiece(across(i % size, size), across(Math.floor(i / size), size));
  }
  const made: AuraBuffers = {
    size,
    ctx,
    img: ctx.createImageData(size, size),
    clouds: [],
    u: new Float32Array(count),
    v: new Float32Array(count),
    spots: new Int32Array(count),
    piece,
    who: new Uint8Array(count),
  };
  BUFFERS.set(canvas, made);
  return made;
}

/** Fill the twisted clouds at this moment. Returns how many pixels the disc has. */
function sampleClouds(buf: AuraBuffers, colors: number, time: number): number {
  const { size, clouds, u, v, spots } = buf;
  while (clouds.length < colors) clouds.push(new Float32Array(size * size));
  let count = 0;
  for (let i = 0; i < size * size; i++) {
    const nx = across(i % size, size);
    const ny = across(Math.floor(i / size), size);
    const r = Math.hypot(nx, ny);
    if (r > CLOUD) continue;
    const twist = 4.4 * (1 - r / CLOUD) + time * 0.1;
    const cs = Math.cos(twist);
    const sn = Math.sin(twist);
    u[i] = (nx * cs - ny * sn) * 3.4 + 3 + time * 0.045;
    v[i] = (nx * sn + ny * cs) * 3.4 + 9 + time * 0.03;
    for (let c = 1; c < colors; c++) clouds[c][i] = cloud(u[i] + c * 37.3, v[i] + c * 53.9);
    if (r < DISC) spots[count++] = i;
  }
  return count;
}

/** The cut that gives each later colour its part of what the colours painted over it leave. */
function cutShares(buf: AuraBuffers, paints: readonly AuraPaint[], disc: number): number[] {
  const { clouds, spots } = buf;
  const cuts = paints.map(() => 0);
  let left = disc;
  for (let c = paints.length - 1; c > 0; c--) {
    const values = clouds[c];
    const need = clamp(paints[c].cover * disc, 0, left * 0.97);
    const cut = need > 0 ? shareCut(values, spots, left, need) : 2;
    cuts[c] = cut;
    let kept = 0;
    for (let i = 0; i < left; i++) {
      if (values[spots[i]] < cut) spots[kept++] = spots[i];
    }
    left = kept;
  }
  return cuts;
}

/** Everything one frame shares between its pixels. */
interface Frame {
  buf: AuraBuffers;
  spec: AuraSpec;
  cuts: number[];
  time: number;
  /** How far the broken pieces have drifted, 0 while the aura is in one piece. */
  drift: number;
  /** The slow swell of a kindled colour. */
  breath: number;
  /** The kindled colours by position, hottest first. */
  flares: number[];
}

/** The place on the whole aura that a pixel shows, and what is found there. */
interface Spot {
  nx: number;
  ny: number;
  r: number;
  angle: number;
  /** The pixel its paint is read from. */
  from: number;
  /** How solid the aura is here, 0 to 1. */
  body: number;
  /** How close the lip of a rip is, 0 to 1. */
  crack: number;
  red: number;
  green: number;
  blue: number;
  /** The colour painted here, counted from 1. */
  who: number;
}

const SPOT: Spot = {
  nx: 0,
  ny: 0,
  r: 0,
  angle: 0,
  from: 0,
  body: 0,
  crack: 0,
  red: 0,
  green: 0,
  blue: 0,
  who: 0,
};

/** The pixel at a place on the canvas, or -1 off its edge. */
function pixelAt(nx: number, ny: number, size: number): number {
  const x = Math.floor(((nx + 1) / 2) * size);
  const y = Math.floor(((ny + 1) / 2) * size);
  return x < 0 || y < 0 || x >= size || y >= size ? -1 : y * size + x;
}

/** Find the drifted piece over this place and move the spot onto it. False between pieces. */
function findPiece({ buf, drift, time }: Frame, spot: Spot): boolean {
  for (let p = 0; p < PIECES.length; p++) {
    const [px, py] = PIECES[p];
    const moved = drift * (1 + 0.18 * Math.sin(time * 0.7 + p * 1.9)) * 2.1;
    const nx = spot.nx - px * moved;
    const ny = spot.ny - py * moved;
    const at = pixelAt(nx, ny, buf.size);
    if (at >= 0 && buf.piece[at] === p && nx * nx + ny * ny < 0.36) {
      spot.nx = nx;
      spot.ny = ny;
      return true;
    }
  }
  return false;
}

/** Where the aura's edge is at this angle: it wavers unsettled and wears ragged in Soulfray. */
function edgeAt({ spec, time }: Frame, { angle, r }: Spot): number {
  let edge = DISC;
  if (spec.unsettled) edge += 0.1 * (noise(angle * 2.2 + 20, time * 1.6) - 0.5);
  if (spec.damage >= 1) {
    const jag = noise(angle * 7 + 50, r * 3 + time * 0.12);
    const fine = noise(angle * 19 + 9, time * 0.2);
    edge -= (0.05 + 0.035 * spec.damage) * jag + 0.05 * fine;
  }
  return edge;
}

/** Tear the rips that run in from the edge out of this spot. */
function tearRips(damage: number, spot: Spot): void {
  const worst = damage === 3;
  const deep = worst ? 0.5 : 0.3;
  const wide = worst ? 0.1 : 0.05;
  const count = worst ? RIPS.length : 4;
  for (let c = 0; c < count; c++) {
    const [angle, length] = RIPS[c];
    const start = DISC - deep * length;
    if (spot.r < start) continue;
    const bend = 0.34 * (noise(spot.r * 9 + c * 13, c * 7 + 2) - 0.5);
    const away = Math.abs(((spot.angle - angle - bend + Math.PI * 5) % TURN) - Math.PI) * spot.r;
    const width = (wide * (spot.r - start)) / (DISC - start);
    if (away < width) spot.body *= smooth(width * 0.72, width, away);
    if (away >= width * 0.7 && away < width + 0.045) {
      spot.crack = Math.max(spot.crack, 1 - (away - width * 0.7) / (0.045 + width * 0.3));
    }
  }
}

/** Unravelling: what is left thins to threads that follow the swirl. */
function thinToThreads(time: number, spot: Spot): void {
  const { nx, ny, angle, r } = spot;
  const strand = Math.sin(angle * 3 + r * 30 - time * 0.5 + 5 * noise(nx * 3.2 + 4, ny * 3.2 + 9));
  spot.body *= smooth(0, 0.45, strand) * (0.7 + 0.3 * noise(nx * 6 + 30, ny * 6 + time * 0.15));
}

/** Work out how solid the aura is at this spot, with every kind of damage taken off. */
function shapeBody(frame: Frame, spot: Spot): void {
  const { buf, spec, drift, time } = frame;
  spot.body = 0;
  spot.crack = 0;
  if (drift > 0 && !findPiece(frame, spot)) return;
  spot.r = Math.hypot(spot.nx, spot.ny);
  if (spot.r > CLOUD) return;
  spot.angle = Math.atan2(spot.ny, spot.nx);
  spot.from = Math.max(0, pixelAt(spot.nx, spot.ny, buf.size));
  const edge = edgeAt(frame, spot);
  spot.body = 1 - smooth(edge - 0.04, edge + 0.03, spot.r);
  if (spot.body <= 0) return;
  if (spec.damage >= 2 && spec.damage < MOST_DAMAGE && spot.r > 0.02) tearRips(spec.damage, spot);
  if (spec.damage >= MOST_DAMAGE) thinToThreads(time, spot);
}

function mixIn(spot: Spot, color: Rgb, amount: number): void {
  spot.red += (color[0] - spot.red) * amount;
  spot.green += (color[1] - spot.green) * amount;
  spot.blue += (color[2] - spot.blue) * amount;
}

const BLEND: Rgb = [0, 0, 0];

/** `from` part of the way to `to`, in a triple reused for every pixel. */
function toward(from: Rgb, to: Rgb, amount: number): Rgb {
  for (let i = 0; i < 3; i++) BLEND[i] = from[i] + (to[i] - from[i]) * amount;
  return BLEND;
}

/** Paint the spot: the ground, each later colour over it, then the shading, lip and rim. */
function paintBody({ buf, spec, cuts, breath }: Frame, spot: Spot): void {
  const [ground] = spec.paints;
  const at = spot.from;
  spot.who = 1;
  spot.red = ground.rgb[0];
  spot.green = ground.rgb[1];
  spot.blue = ground.rgb[2];
  if (ground.heat > 0) mixIn(spot, ground.hot, 0.3 * ground.heat * breath);
  for (let c = 1; c < spec.paints.length; c++) {
    const value = buf.clouds[c][at];
    const over = smooth(cuts[c] - 0.022, cuts[c] + 0.022, value);
    if (over <= 0) continue;
    if (over > 0.5) spot.who = c + 1;
    const { rgb, hot, heat } = spec.paints[c];
    const core = heat > 0 ? smooth(cuts[c], cuts[c] + 0.1, value) : 0;
    const burn = clamp((0.2 * heat + 0.16 * core * heat) * breath, 0, 1);
    mixIn(spot, burn > 0 ? toward(rgb, hot, burn) : rgb, over);
  }
  const flat = spec.lit && spec.paints.length === 1;
  const shade = flat ? 1 : 0.86 + 0.28 * noise(buf.u[at] * 2.4 + 17, buf.v[at] * 2.4 + 41);
  spot.red *= shade;
  spot.green *= shade;
  spot.blue *= shade;
  if (spot.crack > 0) mixIn(spot, LIP, spot.crack * 0.6);
  if (spec.damage < 3 && !spec.lit) {
    mixIn(spot, ground.lift, smooth(DISC - 0.09, DISC - 0.01, spot.r) * 0.45);
  }
}

/** How much of the glow shows over the aura itself, which hides it less as it breaks. */
function glowInside(damage: number, r: number): number {
  if (r > DISC - 0.1) return 1;
  if (damage >= MOST_DAMAGE) return 0.22;
  if (damage >= 2) return 0.5;
  return Math.max(0, 1 - (DISC - 0.1 - r) * 9);
}

const GLOW = { amount: 0, paint: 0 };

/** The glow at a place: tongues of each kindled colour, or a calm aura's faint halo. */
function glowAt({ spec, flares, time, breath }: Frame, nx: number, ny: number): void {
  GLOW.amount = 0;
  GLOW.paint = 0;
  const r = Math.hypot(nx, ny);
  if (flares.length === 0) {
    if (r > DISC - 0.1 && spec.damage === 0 && !spec.lit) {
      GLOW.amount = (1 - smooth(DISC - 0.02, DISC + 0.13, r)) * 0.28;
    }
    return;
  }
  if (r === 0) return;
  const cs = nx / r;
  const sn = ny / r;
  const inside = glowInside(spec.damage, r) * (1 - smooth(0.84, 0.99, r)) * breath;
  if (inside <= 0) return;
  flares.forEach((paint, f) => {
    const { heat } = spec.paints[paint];
    const wave =
      noise(cs * 3 + f * 19 + 5, sn * 3 - time * 0.55) * 0.75 +
      noise(cs * 7 + 3, sn * 7 + time * 0.9 + f * 31) * 0.45;
    const reach = (0.07 + 0.115 * heat) * (0.35 + wave);
    // Two glows share the rim between them, each on its own stretch of it.
    let stretch = 1;
    if (flares.length > 1) {
      const lean = f > 0 ? 0.06 : 0;
      const drift = noise(cs * 1.7 + f * 23 + 8, sn * 1.7 + time * 0.12);
      stretch = smooth(0.38, 0.6, drift + lean);
    }
    const amount =
      (1 - smooth(DISC - 0.05, DISC + reach, r)) * (0.3 + 0.22 * heat) * stretch * inside;
    if (amount > GLOW.amount) {
      GLOW.amount = amount;
      GLOW.paint = paint;
    }
  });
}

/** Lay the aura over its glow at one pixel, and remember whose colour it is. */
function layPixel({ buf, spec, flares }: Frame, i: number, spot: Spot): void {
  const { data } = buf.img;
  const o = i * 4;
  const glow = GLOW.amount * (1 - spot.body);
  const alpha = spot.body + glow;
  if (alpha <= 0.004) {
    data[o + 3] = 0;
    return;
  }
  const { lift } = spec.paints[GLOW.paint];
  data[o] = (spot.red * spot.body + lift[0] * glow) / alpha;
  data[o + 1] = (spot.green * spot.body + lift[1] * glow) / alpha;
  data[o + 2] = (spot.blue * spot.body + lift[2] * glow) / alpha;
  data[o + 3] = 255 * clamp(alpha, 0, 1);
  if (spot.body > 0.35) buf.who[i] = spot.who;
  else if (flares.length > 0 && glow > 0.12) buf.who[i] = GLOW.paint + 1;
}

function driftAt(damage: number): number {
  if (damage >= MOST_DAMAGE) return 0.2;
  return damage === 4 ? 0.1 : 0;
}

/** Draw the aura onto `canvas`. `time` is in seconds and moves the swirl. */
export function drawAura(canvas: HTMLCanvasElement, spec: AuraSpec, time: number): void {
  const buf = buffersFor(canvas);
  if (!buf || spec.paints.length === 0) return;
  const { size } = buf;
  buf.who.fill(0);
  const disc = sampleClouds(buf, spec.paints.length, time * (spec.unsettled ? 3.2 : 1));
  const frame: Frame = {
    buf,
    spec,
    cuts: cutShares(buf, spec.paints, disc),
    time,
    drift: driftAt(spec.damage),
    breath: 0.86 + 0.14 * Math.sin(time * 2.1),
    flares: spec.paints
      .map((_paint, i) => i)
      .filter((i) => spec.paints[i].heat > 0)
      .sort((a, b) => spec.paints[b].heat - spec.paints[a].heat),
  };
  for (let i = 0; i < size * size; i++) {
    const nx = across(i % size, size);
    const ny = across(Math.floor(i / size), size);
    SPOT.nx = nx;
    SPOT.ny = ny;
    shapeBody(frame, SPOT);
    if (SPOT.body > 0) paintBody(frame, SPOT);
    glowAt(frame, nx, ny);
    layPixel(frame, i, SPOT);
  }
  buf.ctx.putImageData(buf.img, 0, 0);
}

/**
 * Which colour was drawn at a point of the canvas, by its position in the spec's paints, or
 * null where there is none. `fx` and `fy` run from 0 to 1 across the canvas.
 */
export function colorAt(canvas: HTMLCanvasElement, fx: number, fy: number): number | null {
  const buf = BUFFERS.get(canvas);
  if (!buf) return null;
  const at = pixelAt(fx * 2 - 1, fy * 2 - 1, buf.size);
  const who = at < 0 ? 0 : buf.who[at];
  return who > 0 ? who - 1 : null;
}
