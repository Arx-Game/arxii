import { useAppDispatch } from '@/store/hooks';
import { hydrateActiveCharacter, setBrowsingIdentity } from '@/store/gameSlice';
import { writeTabIdentity } from '@/store/browsingIdentity';
import { useSelectCharacterMutation } from './queries';
import type { MyRosterEntry } from './types';

/**
 * Pick a character for this tab and save the pick on the server.
 *
 * This tab's own identity is written first (#3479), so every page that reads
 * `useBrowsingIdentity` changes at once, without waiting for the server.
 */
export function useSelectCharacter(): (entry: MyRosterEntry) => void {
  const dispatch = useAppDispatch();
  const { mutate } = useSelectCharacterMutation();
  return (entry) => {
    writeTabIdentity(entry);
    dispatch(setBrowsingIdentity(entry.id));
    dispatch(hydrateActiveCharacter({ name: entry.name, entryId: entry.id }));
    mutate(entry.id);
  };
}
