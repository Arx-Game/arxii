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

/** The name of the swatch that shows a color off the wheel: "Teal (exact shade)". */
export const wheelSwatchLabel = (color: ShownColor) => `${color.name} (exact shade)`;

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

/** A row of swatches for a second color: the listed colors, and the wheel's when used. */
export function colorSwatches(options: FormTraitOption[], color: ShownColor | null) {
  const listed = options.map((o) => ({
    value: o.id,
    label: o.display_name,
    hex: o.color_hex,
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
