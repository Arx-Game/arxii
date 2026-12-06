/**
 * What people read for each kind of entry: a like, a struggle and a goal (#5381).
 *
 * The three rows of `ENTRY_LABELS` are the only place the web client spells these names.
 * Every chip, heading fallback, button and error that names a kind reads them here, so
 * giving a kind another name for players is a change to its one row. The value a kind is
 * stored and sent as (`'struggle'`) is code and does not follow the name. The server's own
 * rows are `EntryNames` in `world/secrets/constants.py`; the section headings on Final
 * Touches are the server's copy rows, and these are only what shows before they load.
 */

import type { EntryTag } from './types';

/** A kind of entry as the server sends it: a like, a struggle or a goal. */
export type EntryKind = EntryTag['entry_kind'];

export interface EntryLabels {
  /** The name for one: "Struggle". */
  one: string;
  /** The name for one inside a sentence: "struggle". */
  oneLower: string;
  /** The name for several: "Struggles". */
  many: string;
  /** The name for several inside a sentence: "struggles". */
  manyLower: string;
  /** What the button that adds one reads: "Add struggle". */
  add: string;
}

function labelsFor(one: string, many: string): EntryLabels {
  return {
    one,
    oneLower: one.toLowerCase(),
    many,
    manyLower: many.toLowerCase(),
    add: `Add ${one.toLowerCase()}`,
  };
}

export const ENTRY_LABELS: Record<EntryKind, EntryLabels> = {
  like: labelsFor('Like', 'Likes'),
  struggle: labelsFor('Struggle', 'Struggles'),
  goal: labelsFor('Goal', 'Goals'),
};
