/**
 * The client's fonts, named here and nowhere else (#5711).
 *
 * `tailwind.config.js` turns the stacks into `font-serif`, `font-sans` and `font-mono`. A
 * stylesheet reads the same stacks with `theme('fontFamily.serif')`, and code that draws text
 * itself (the region map's canvas, the battle map's SVG) imports them. The font files are
 * declared in `fonts.css`.
 */

/** Titles, and text a player reads: poses, descriptions, journals, lore. */
export const SERIF = ['"Brygada 1918"', 'Georgia', 'serif'];

/** Buttons, menus, tables, and forms. */
export const SANS = ['"Sofia Sans Semi Condensed"', 'system-ui', 'sans-serif'];

/** Typed commands, codes, and raw output, where the characters must line up. */
export const MONO = ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'];
