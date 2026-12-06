/**
 * The words the sheet's likes, struggles and goals read in more than one place (#5381):
 * how an entry is seen, and a count of uses.
 */

import type { EntryVisibilityFields } from '@/goals/types';
import { SECRET_LEVELS } from '@/secrets/types';

/** How a public entry is known. */
export const REACH_WORD: Record<'rumor' | 'well_known', string> = {
  well_known: 'Well known',
  rumor: 'Rumor',
};

/** Who can see an entry, in the words the visibility control uses. */
export function visibilityWord(entry: EntryVisibilityFields): string {
  if (entry.visibility !== 'public') return entry.is_shareable ? 'Shareable' : 'Private';
  if (entry.public_reach === 'well_known') return REACH_WORD.well_known;
  const level = SECRET_LEVELS.find((row) => row.value === entry.secret_level);
  return level ? `${REACH_WORD.rumor}: ${level.label}` : REACH_WORD.rumor;
}

/** "3 uses", "1 use". */
export function usesWord(count: number): string {
  return `${count} ${count === 1 ? 'use' : 'uses'}`;
}
