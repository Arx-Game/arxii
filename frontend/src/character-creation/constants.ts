import type { Stats } from './types';

/** Stat categories, in the order the Attributes stage and Review list them. They carried a
 *  gloss each ("the body", "the company"); the owner had them removed as unnecessary
 *  (#5223, 2026-11-20). */
export const STAT_CATEGORIES: { label: string; stats: (keyof Stats)[] }[] = [
  { label: 'Physical', stats: ['strength', 'agility', 'stamina'] },
  { label: 'Social', stats: ['charm', 'presence', 'composure'] },
  { label: 'Mental', stats: ['intellect', 'wits', 'stability'] },
  { label: 'Meta', stats: ['luck', 'perception', 'willpower'] },
];

/** `TraitCategory.MAGIC` on the server: the skills magical rolls add as terms. */
export const MAGIC_SKILL_CATEGORY = 'magic';

/**
 * The tag on a path, tradition or beginning whose content is not written yet (#5197, owner
 * ruling 2026-11-18). The choice stays listed and can still be picked; the server works the
 * flag out from the content (`not_yet_implemented`), so the tag goes when the content exists.
 */
export const NOT_YET_IMPLEMENTED = 'Not Yet Implemented';
