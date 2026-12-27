/**
 * Taking this tab to a character (#5844), and saving its choice before a socket opens.
 *
 * Login puts a new socket on the account's saved character (ADR-0294), so whatever opens
 * one saves the character it is for first. Selecting is not presence (ADR-0241): a place
 * that only selects (the Hall card, `useLoanEndFallback`) does not use this.
 */
import { toast } from 'sonner';

import { queryClient } from '@/queryClient';
import { postSelectEntry } from '@/roster/api';
import type { MyRosterEntry } from '@/roster/types';
import { writeTabIdentity } from './browsingIdentity';
import { setActiveSession, setBrowsingIdentity, startSession } from './gameSlice';
import type { AppDispatch, RootState } from './store';

/** How long a socket waits for the save before it opens without it. */
const SAVE_WAIT_MS = 3000;

/** How old the account may be for a reload to trust the saved character it names. */
const ACCOUNT_FRESH_MS = 10_000;

/** Saves the account's character, and reads the account again once the server has it. */
async function saveChoice(entryId: number): Promise<void> {
  await postSelectEntry(entryId);
  void queryClient.invalidateQueries({ queryKey: ['account'] });
}

/**
 * The character a notice is about, read when it is pressed: none once the player no
 * longer has it.
 */
export function myRosterEntry(
  matches: (entry: MyRosterEntry) => boolean
): MyRosterEntry | undefined {
  return queryClient.getQueryData<MyRosterEntry[]>(['my-roster-entries'])?.find(matches);
}

/** Waits for a save to end either way, and gives up on one that hangs. */
async function waitForSave(save: Promise<unknown>): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    // Whoever saves says a failure; here it only ends the wait.
    save.catch(() => {}),
    new Promise<void>((resolve) => {
      timer = setTimeout(resolve, SAVE_WAIT_MS);
    }),
  ]);
  clearTimeout(timer);
}

/**
 * The one way a tab changes its character: the header menu, the character tabs and the
 * notices with a button. Writes the tab's identity, sets it in the store and brings up
 * or starts the session. Without an open connection it then saves the choice, waits for
 * that, and connects; a failed or hanging save still connects.
 *
 * Reads the sessions when it runs, so a notice pressed late starts an ended one again.
 * A component with `useSelectCharacterMutation` passes its `mutateAsync` as `save`.
 */
export function switchTabCharacter(
  entry: MyRosterEntry,
  connect: (name: MyRosterEntry['name']) => unknown,
  save: (entryId: number) => Promise<unknown> = (entryId) =>
    saveChoice(entryId).catch((error: Error) => {
      toast.error(error.message);
      throw error;
    })
) {
  return async (dispatch: AppDispatch, getState: () => RootState): Promise<void> => {
    const { id, name } = entry;
    const session = getState().game.sessions[name];
    writeTabIdentity(entry);
    dispatch(setBrowsingIdentity(id));
    dispatch(session ? setActiveSession(name) : startSession(name));
    if (session?.isConnected) return;
    // A failure is said by `save`; the socket still asks for this character by name.
    await waitForSave(save(id));
    // The player may have left the world while the save was out.
    if (getState().game.sessions[name]) connect(name);
  };
}

/**
 * The notices that know a character only by the name its session is kept under. A session
 * keeps that name when the character is renamed while played, so a name the roster no
 * longer lists only brings up the session already open under it.
 */
export function switchToSession(
  name: MyRosterEntry['name'],
  connect: (name: MyRosterEntry['name']) => unknown
) {
  return (dispatch: AppDispatch): void => {
    const entry = myRosterEntry((each) => each.name === name);
    if (entry) void dispatch(switchTabCharacter(entry, connect));
    else dispatch(setActiveSession(name));
  };
}

/**
 * For a socket that opens by itself (a reload, a reconnect): saves `entryId` first. Says
 * nothing when it fails, and gives up on a save that hangs.
 */
export async function saveBeforeSocket(entryId: number): Promise<void> {
  await waitForSave(saveChoice(entryId));
}

/**
 * The entry a tab arriving at the game has to save before its socket opens: none when the
 * account, just read, already names it. An older account may have been overtaken by
 * another tab, so then the choice is saved again.
 */
export function unsavedEntryId(
  account: RootState['auth']['account'],
  name: MyRosterEntry['name']
): number | undefined {
  const entryId = account?.available_characters.find((each) => each.name === name)?.roster_entry_id;
  const readAt = queryClient.getQueryState(['account'])?.dataUpdatedAt ?? 0;
  const fresh = Date.now() - readAt < ACCOUNT_FRESH_MS;
  return fresh && account?.selected_entry?.id === entryId ? undefined : entryId;
}
