/**
 * Which character the viewer is playing right now (#5373).
 *
 * The play session's focused character (`state.game.active`, a name) matched against the
 * viewer's roster entries, the same way the game window finds `viewerSheetId`. It is not
 * `useActiveCharacterId`: that hook reads this tab's browsing identity, which can differ from
 * the character the session is playing. Whether a roll is the viewer's own is decided by
 * persona, in `useViewerPersonaIds`.
 */

import { useMemo } from 'react';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import type { MyRosterEntry } from '@/roster/types';
import { useAppSelector } from '@/store/hooks';

/** The roster entry of the character this session is playing, or null. */
export function usePlayedRosterEntry(): MyRosterEntry | null {
  const activeCharacterName = useAppSelector((state) => state.game.active);
  const { data: myRosterEntries = [] } = useMyRosterEntriesQuery();
  return useMemo(
    () => myRosterEntries.find((entry) => entry.name === activeCharacterName) ?? null,
    [myRosterEntries, activeCharacterName]
  );
}

/** The character sheet id of the played character; it is the character's own pk. */
export function useViewerSheetId(): number | null {
  return usePlayedRosterEntry()?.character_id ?? null;
}
