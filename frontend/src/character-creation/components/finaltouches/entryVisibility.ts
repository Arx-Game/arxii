/**
 * Who can see a like, a struggle or a goal on a draft (#5381), as plain values: the
 * private shape an entry starts in, and the one shape the server stores for each
 * choice. `PersonalEntries.tsx` draws the controls.
 */

import { SECRET_LEVELS } from '@/secrets/types';
import type { DraftEntryVisibility, DraftQuirk } from '../../types';

/** A private entry that is not shared: what an entry is until its player says otherwise. */
export const PRIVATE_ENTRY: DraftEntryVisibility = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
};

/** The level a rumor starts on: Uncommon Knowledge, the lowest of the four. */
export const DEFAULT_RUMOR_LEVEL: number = SECRET_LEVELS[0].value;

/**
 * An entry's visibility in the one shape the server stores for it
 * (`VisibilityChoice.as_draft_keys`): a private entry has no reach and no level, a well
 * known entry has neither the shareable flag nor a level, and a rumor has its level.
 * An entry saved before these keys existed has none of them and reads as private.
 */
export function visibilityFromDraft(entry: Partial<DraftEntryVisibility>): DraftEntryVisibility {
  if (entry.visibility !== 'public') {
    return { ...PRIVATE_ENTRY, is_shareable: entry.is_shareable === true };
  }
  if (entry.public_reach === 'well_known') {
    return {
      visibility: 'public',
      is_shareable: false,
      public_reach: 'well_known',
      secret_level: null,
    };
  }
  return {
    visibility: 'public',
    is_shareable: false,
    public_reach: 'rumor',
    secret_level: entry.secret_level ?? DEFAULT_RUMOR_LEVEL,
  };
}

/** A quirk on the page, with the key its row keeps while the list changes. */
export interface KeyedQuirk {
  key: number;
  quirk: DraftQuirk;
}

/** Whether the player has written anything on a quirk's row. */
export function quirkIsWritten(quirk: DraftQuirk): boolean {
  return quirk.name.trim() !== '' || quirk.description.trim() !== '';
}
