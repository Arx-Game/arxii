/**
 * How each tier's name looks on the region map (owner ruling 2026-12-07): at a glance an
 * empire's name reads as an empire's and a county's as a county's. Empire and kingdom names
 * sprawl, in wide-set capitals and translucent ink, across the land they name; duchy, county
 * and barony names step down in size, weight and colour. Its own module, with no imports, so
 * both the pure placement (`mapViews`) and the drawing (`regionMapCanvas`) read it.
 *
 * The faces are the two `index.html` loads, at weights it loads: Cinzel (inscription
 * capitals) for the empire, kingdom and duchy, EB Garamond for the county and barony.
 */

export type NameTier = 'empire' | 'kingdom' | 'duchy' | 'county' | 'barony';

export interface NameStyle {
  family: string;
  /** Font size in screen pixels, at every zoom. */
  px: number;
  weight: number;
  italic: boolean;
  /** Set in capitals. */
  upper: boolean;
  /** Extra space between letters, in screen pixels. */
  spacing: number;
  fill: string;
  /** The pale outline that lifts the name off the terrain, and its width. */
  halo: string;
  haloWidth: number;
  /**
   * A sprawl name lies under the others: it is drawn first, and it keeps clear only of the
   * other sprawl names, so an empire's name never hides the duchies inside it.
   */
  sprawl: boolean;
}

const CINZEL = '"Cinzel", Georgia, serif';
const GARAMOND = '"EB Garamond", Georgia, serif';

export const NAME_STYLES: Record<NameTier, NameStyle> = {
  empire: {
    family: CINZEL,
    px: 34,
    weight: 600,
    italic: false,
    upper: true,
    spacing: 12,
    fill: 'rgba(100, 22, 32, 0.42)',
    halo: 'rgba(255, 250, 240, 0.25)',
    haloWidth: 2,
    sprawl: true,
  },
  kingdom: {
    family: CINZEL,
    px: 24,
    weight: 600,
    italic: false,
    upper: true,
    spacing: 6,
    fill: 'rgba(28, 36, 92, 0.55)',
    halo: 'rgba(255, 250, 240, 0.35)',
    haloWidth: 2,
    sprawl: true,
  },
  duchy: {
    family: CINZEL,
    px: 18,
    weight: 700,
    italic: false,
    upper: false,
    spacing: 1,
    fill: '#2e1a08',
    halo: 'rgba(255, 250, 240, 0.9)',
    haloWidth: 3,
    sprawl: false,
  },
  county: {
    family: GARAMOND,
    px: 16,
    weight: 400,
    italic: true,
    upper: false,
    spacing: 0,
    fill: '#1f1810',
    halo: 'rgba(255, 250, 240, 0.9)',
    haloWidth: 3,
    sprawl: false,
  },
  barony: {
    family: GARAMOND,
    px: 13,
    weight: 400,
    italic: false,
    upper: false,
    spacing: 0,
    fill: '#1a140c',
    halo: 'rgba(255, 250, 240, 0.9)',
    haloWidth: 3,
    sprawl: false,
  },
};

/**
 * The name style a level reads in, by `AreaLevel`: EMPIRE (65) and every rung above it,
 * KINGDOM (60), DUCHY (56), COUNTY (53), and BARONY (40) or anything smaller.
 */
export function nameTierOfLevel(level: number): NameTier {
  if (level >= 65) return 'empire';
  if (level >= 60) return 'kingdom';
  if (level >= 56) return 'duchy';
  if (level >= 53) return 'county';
  return 'barony';
}

/** The canvas `font` string for a tier. */
export function nameFont(tier: NameTier): string {
  const style = NAME_STYLES[tier];
  return `${style.italic ? 'italic ' : ''}${style.weight} ${style.px}px ${style.family}`;
}

/** The text as a tier shows it: capitals for the sprawl names. */
export function nameText(text: string, tier: NameTier): string {
  return NAME_STYLES[tier].upper ? text.toLocaleUpperCase() : text;
}

/**
 * Set a canvas up to draw or measure a tier's name. Letter spacing is set where the browser
 * supports it; `measureText` then counts it, so placement and drawing agree either way.
 */
export function applyNameStyle(ctx: CanvasRenderingContext2D, tier: NameTier): void {
  const style = NAME_STYLES[tier];
  ctx.font = nameFont(tier);
  if ('letterSpacing' in ctx) ctx.letterSpacing = `${style.spacing}px`;
}
