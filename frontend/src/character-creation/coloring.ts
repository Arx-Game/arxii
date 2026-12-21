/**
 * A draft's customized colors as the Customize panel reads and sends them (#5611).
 * The components are in `components/appearance/` (`TraitBlock`, `ColorCustomize`).
 */
import type { ColorWrite, DraftColoringWrite } from './api';
import type { DraftColoring, FormTrait, FormTraitOption, ShownColor } from './types';

/** The value the swatch of a color off the wheel carries in a row of options. */
export const WHEEL_SWATCH = -1;

/** A color goes into a style and into the color input, so the page checks it too. */
export const HEX = /^#[0-9a-fA-F]{6}$/;

/**
 * The name of the swatch that shows a color off the wheel: "Teal". A wheel color close
 * to a listed color carries that color's name, so the row then holds two swatches of one
 * name (owner wording 2026-12-21).
 */
export const wheelSwatchLabel = (color: ShownColor) => color.name;

/** A stored color as a save sends it back, unchanged. */
export function colorWrite(color: ShownColor): ColorWrite {
  return color.custom
    ? { color_hex: color.color_hex, description: color.description }
    : { option: color.option, shade: color.shade, description: color.description };
}

/** The feature's coloring as it stands: the save that is out, or what the draft holds. */
export function currentColoring(
  trait: FormTrait,
  row: DraftColoring | null,
  selectedId: number | null,
  asked: DraftColoringWrite | null
): DraftColoringWrite | null {
  if (asked) return asked;
  if (row) {
    return {
      trait: trait.id,
      base: colorWrite(row.base_color),
      pattern: row.pattern,
      second: row.second_color ? colorWrite(row.second_color) : null,
    };
  }
  return selectedId === null ? null : { trait: trait.id, base: { option: selectedId } };
}

/**
 * A row of swatches: the listed colors, and the wheel's when one is used. `ownIds` marks
 * the colors outside the feature's ordinary list, which are drawn dashed.
 */
export function colorSwatches(
  options: FormTraitOption[],
  color: ShownColor | null,
  ownIds?: Set<number>
) {
  const listed = options.map((o) => ({
    value: o.id,
    label: o.display_name,
    hex: o.color_hex,
    beyond: ownIds ? !ownIds.has(o.id) : false,
  }));
  if (!color?.custom) return listed;
  return [
    ...listed,
    {
      value: WHEEL_SWATCH,
      label: wheelSwatchLabel(color),
      hex: color.color_hex,
      beyond: color.uncanny,
      fixed: true,
    },
  ];
}

/**
 * The save a swatch press makes on a customized feature: its pattern and second color
 * are kept, and the new color starts at its own shade with no description. Null when the
 * press is a plain pick, or clears the feature.
 */
export function customizedPress(
  trait: FormTrait,
  row: DraftColoring | null,
  selectedId: number | null,
  asked: DraftColoringWrite | null,
  optionId: number | null
): DraftColoringWrite | null {
  if (optionId === null) return null;
  if (!row && !asked) return null;
  const current = currentColoring(trait, row, selectedId, asked);
  return current ? { ...current, base: { option: optionId } } : null;
}

/** What a color feature's name column reads, from its coloring row and its pick. */
export function shownColoring(row: DraftColoring | null, chosen: FormTraitOption | null) {
  if (!row) {
    return {
      words: chosen?.display_name ?? '',
      pressedLabel: chosen?.display_name,
      uncanny: Boolean(chosen?.uncanny),
      customized: false,
    };
  }
  const base = row.base_color;
  return {
    words: row.words,
    // The name of the pressed swatch. The pointer or the focus on it shows the whole
    // coloring, so a swatch that keeps the focus after a press never hides the words.
    pressedLabel: base.custom ? wheelSwatchLabel(base) : chosen?.display_name,
    uncanny: base.uncanny || Boolean(row.second_color?.uncanny),
    customized: Boolean(row.pattern || base.custom || base.shade),
  };
}

/** The swatch a color feature shows pressed: the save that is out, else what is stored. */
export function pressedSwatch(
  row: DraftColoring | null,
  selectedId: number | null,
  asked: DraftColoringWrite | null
): number | null {
  const stored = row?.base_color.custom ? WHEEL_SWATCH : selectedId;
  return asked?.base.option ?? stored;
}
