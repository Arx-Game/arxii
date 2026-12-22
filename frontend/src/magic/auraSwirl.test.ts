import { describe, expect, it, vi } from 'vitest';
import {
  MOST_DAMAGE,
  auraPaints,
  colorAt,
  drawAura,
  hexToOklab,
  noise,
  oklabToRgb,
  type AuraColorInput,
  type AuraSpec,
} from '@/magic/auraSwirl';

const SIZE = 84;
const DEVOTION = '#2f8a74';
const FURY = '#d23b2a';
const MALICE = '#5b2a6f';

/** jsdom has no canvas: a real pixel buffer behind a stand-in context. */
function makeCanvas() {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = SIZE;
  const data = new Uint8ClampedArray(SIZE * SIZE * 4);
  const context = { createImageData: vi.fn(() => ({ data })), putImageData: vi.fn() };
  vi.spyOn(canvas, 'getContext').mockReturnValue(context as unknown as CanvasRenderingContext2D);
  return { canvas, data, context };
}

function specOf(colors: AuraColorInput[], over: Partial<AuraSpec> = {}): AuraSpec {
  return { paints: auraPaints(colors), damage: 0, unsettled: false, ...over };
}

/** The part of the named pixels each colour holds, and how many pixels carry a name, looking
 * no further out than `within` (0.55 is the disc's own edge; the default reads the glow too). */
function reading(canvas: HTMLCanvasElement, colors: number, within = 2) {
  const held = Array.from({ length: colors }, () => 0);
  let named = 0;
  for (let y = 0; y < SIZE; y++) {
    for (let x = 0; x < SIZE; x++) {
      const who = colorAt(canvas, (x + 0.5) / SIZE, (y + 0.5) / SIZE);
      const r = Math.hypot(((x + 0.5) / SIZE) * 2 - 1, ((y + 0.5) / SIZE) * 2 - 1);
      if (who === null || r > within) continue;
      held[who]++;
      named++;
    }
  }
  return { parts: held.map((count) => count / named), named };
}

const CALM: AuraColorInput[] = [
  { hex: DEVOTION, share: 62 },
  { hex: MALICE, share: 22 },
  { hex: FURY, share: 16 },
];

describe('drawAura', () => {
  it.each([
    ['one colour', [100]],
    ['two colours', [70, 30]],
    ['three colours', [62, 22, 16]],
    ['five colours', [40, 25, 15, 12, 8]],
  ])('gives each of %s its share of the disc', (_name, shares) => {
    const { canvas } = makeCanvas();
    drawAura(canvas, specOf(shares.map((share) => ({ hex: FURY, share }))), 8);
    const { parts } = reading(canvas, shares.length);
    parts.forEach((part, i) => expect(Math.abs(part - shares[i] / 100)).toBeLessThan(0.03));
  });

  it('names the colour that is drawn at a point', () => {
    // Three colours far apart, so the nearest one to a pixel is not in doubt.
    const hexes = ['#e03020', '#20c040', '#2040e0'];
    const { canvas, data } = makeCanvas();
    const paints = auraPaints(hexes.map((hex, i) => ({ hex, share: [50, 30, 20][i] })));
    drawAura(canvas, { paints, damage: 0, unsettled: false }, 8);
    let agreed = 0;
    let asked = 0;
    for (let y = 0; y < SIZE; y++) {
      for (let x = 0; x < SIZE; x++) {
        const who = colorAt(canvas, (x + 0.5) / SIZE, (y + 0.5) / SIZE);
        const nx = ((x + 0.5) / SIZE) * 2 - 1;
        const ny = ((y + 0.5) / SIZE) * 2 - 1;
        if (who === null || Math.hypot(nx, ny) > 0.44) continue;
        const o = (y * SIZE + x) * 4;
        const away = paints.map(({ rgb }) =>
          Math.hypot(data[o] - rgb[0], data[o + 1] - rgb[1], data[o + 2] - rgb[2])
        );
        asked++;
        if (away.indexOf(Math.min(...away)) === who) agreed++;
      }
    }
    expect(asked).toBeGreaterThan(500);
    // The rest are the soft borders, where two colours are half mixed.
    expect(agreed / asked).toBeGreaterThan(0.97);
  });

  it('spreads a kindled colour further at each strength and burns past the edge', () => {
    const drawn = [0, 1 / 3, 2 / 3, 1].map((glow) => {
      const { canvas } = makeCanvas();
      const colors = CALM.map((color) => (color.hex === FURY ? { ...color, glow } : color));
      drawAura(canvas, specOf(colors), 8);
      return { inside: reading(canvas, 3, 0.55).parts, named: reading(canvas, 3).named };
    });
    for (let i = 1; i < drawn.length; i++) {
      expect(drawn[i].inside[2]).toBeGreaterThan(drawn[i - 1].inside[2]);
      expect(drawn[i].named).toBeGreaterThan(drawn[i - 1].named);
    }
    // At its strongest Fury takes 36% of what it did not cover: 16 + 84 * 0.36 = 46%. The calm
    // colours split the other 54% as they did before, 62 to 22.
    [0.4, 0.14, 0.46].forEach((part, i) =>
      expect(Math.abs(drawn[3].inside[i] - part)).toBeLessThan(0.03)
    );
  });

  it('shows a kindled colour that has earned no share of the aura', () => {
    const { canvas } = makeCanvas();
    drawAura(
      canvas,
      specOf([
        { hex: DEVOTION, share: 100 },
        { hex: FURY, share: 0, glow: 0.3 },
      ]),
      8
    );
    expect(reading(canvas, 2).parts[1]).toBeGreaterThan(0.05);
  });

  it('draws every Soulfray stage differently and leaves less of the aura at the last', () => {
    const frames = [0, 1, 2, 3, 4, 5].map((damage) => {
      const { canvas, data } = makeCanvas();
      drawAura(canvas, specOf(CALM, { damage }), 8);
      return { pixels: data.slice(), solid: data.filter((v, i) => i % 4 === 3 && v > 90).length };
    });
    frames.forEach((frame, i) =>
      frames.slice(i + 1).forEach((later) => expect(later.pixels).not.toEqual(frame.pixels))
    );
    expect(frames[1].solid).toBeLessThan(frames[0].solid);
    expect(frames[MOST_DAMAGE].solid).toBeLessThan(frames[0].solid * 0.7);
  });

  it('moves with time and reuses its buffer', () => {
    const { canvas, data, context } = makeCanvas();
    drawAura(canvas, specOf(CALM), 8);
    const first = data.slice();
    drawAura(canvas, specOf(CALM), 12);
    expect(data).not.toEqual(first);
    drawAura(canvas, specOf(CALM), 8);
    expect(data).toEqual(first);
    expect(context.createImageData).toHaveBeenCalledTimes(1);
  });

  it('names nothing outside the aura or before it is drawn', () => {
    const { canvas } = makeCanvas();
    expect(colorAt(canvas, 0.5, 0.5)).toBeNull();
    drawAura(canvas, specOf(CALM), 8);
    expect(colorAt(canvas, 0.01, 0.01)).toBeNull();
    expect(colorAt(canvas, 1.2, 0.5)).toBeNull();
    expect(colorAt(canvas, 0.5, 0.5)).not.toBeNull();
  });
});

describe('hexToOklab', () => {
  it('reads #ff0000 as the CSS Color 4 reference gives it, oklab(0.628 0.2249 0.1258)', () => {
    const [lightness, a, b] = hexToOklab('#ff0000');
    expect(lightness).toBeCloseTo(0.628, 3);
    expect(a).toBeCloseTo(0.2249, 3);
    expect(b).toBeCloseTo(0.1258, 3);
  });

  it('comes back from OKLab as the colour it was', () => {
    oklabToRgb(hexToOklab('#2f8a74')).forEach((channel, i) =>
      expect(Math.round(channel)).toBe([0x2f, 0x8a, 0x74][i])
    );
  });

  it('refuses a string that is not #RRGGBB, which an aura draws in the neutral grey', () => {
    expect(() => hexToOklab('red')).toThrow(RangeError);
    expect(auraPaints([{ hex: 'red', share: 1 }])[0].rgb.map(Math.round)).toEqual([140, 140, 140]);
  });
});

describe('noise', () => {
  it('matches the approved demo at a fixed point', () => {
    // 0.3189504 is the demo's own noise(3.3, 9.7), run from its <script> with its seed 20261120.
    expect(noise(3.3, 9.7)).toBeCloseTo(0.3189504, 9);
  });
});
