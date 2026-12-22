/**
 * The kindled chip's wording (#5347). A kindled resonance shows the strength word staff wrote
 * and nothing else ("Blazing"); the chip's styling says it is kindled, and a screen reader is
 * told in words through `kindledLabel`.
 */

/** The strength word with its first letter capitalized, whatever case staff typed it in. */
export function kindledWord(strength: string): string {
  return `${strength.charAt(0).toUpperCase()}${strength.slice(1)}`;
}

/** What a screen reader hears for the chip: "Kindled Blazing". */
export function kindledLabel(strength: string): string {
  return `Kindled ${kindledWord(strength)}`;
}

/** How often a screen re-reads what is kindled; it changes as a scene or a fight moves. */
export const KINDLED_RESONANCES_REFETCH_MS = 30_000;
