import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { pageBackgroundStyle } from './usePageBackgrounds';

describe('pageBackgroundStyle', () => {
  it('returns a cover backgroundImage when art_url is set for the slot', () => {
    const style = pageBackgroundStyle(
      [{ slot: 'homepage', art_url: 'https://example.com/hero.jpg' }],
      'homepage',
      'Homepage'
    );
    expect(style.backgroundImage).toBe('url(https://example.com/hero.jpg)');
    expect(style.backgroundSize).toBe('cover');
  });

  it('falls back to a gradient when no art is set for the slot', () => {
    const style = pageBackgroundStyle(
      [{ slot: 'homepage', art_url: null }],
      'homepage',
      'Homepage'
    );
    expect(style.background).toMatch(/^linear-gradient/);
  });

  it('falls back to a gradient when backgrounds have not loaded yet', () => {
    const style = pageBackgroundStyle(undefined, 'homepage', 'Homepage');
    expect(style.background).toMatch(/^linear-gradient/);
  });
});

/** A theme's colour variables, read from the stylesheet the app loads. */
function themeVariables(selector: string): Record<string, string> {
  const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8');
  const start = css.indexOf(`\n  ${selector} {`);
  const block = css.slice(start, css.indexOf('}', start));
  return Object.fromEntries(
    [...block.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((match) => [match[1], match[2]])
  );
}

/** WCAG relative luminance of an HSL colour. */
function luminance(hue: number, saturation: number, lightness: number): number {
  const s = saturation / 100;
  const l = lightness / 100;
  const channel = (n: number) => {
    const k = (n + hue / 30) % 12;
    const value = l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(8) + 0.0722 * channel(4);
}

function contrast(a: number, b: number): number {
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

// Regression for black text on a dark gradient in the light theme, where a page has no art.
describe('the gradient of a page with no art', () => {
  it.each([':root', '.dark'])('can be read with the text of %s', (selector) => {
    const theme = themeVariables(selector);
    const [hue, saturation, lightness] = theme['--foreground'].split(' ').map(parseFloat);
    const text = luminance(hue, saturation, lightness);

    for (const seed of ['Roster', 'Game Client']) {
      const background = String(pageBackgroundStyle([], 'roster', seed).background).replace(
        /var\((--[\w-]+)\)/g,
        (_, name: string) => theme[name]
      );
      const stops = [...background.matchAll(/hsl\((\d+), (\d+)%, (\d+)%\)/g)];

      expect(stops).toHaveLength(2);
      for (const [, h, s, l] of stops) {
        expect(contrast(text, luminance(+h, +s, +l))).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});
