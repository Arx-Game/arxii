/**
 * The journal of one entry on the sheet (#5381): what a player has written about a like,
 * a struggle or a goal, and the write that adds to it.
 *
 * There is one journal on the server (`GoalJournal`), read through two doors: the entries
 * about a goal at `/api/goals/journals/?goal=` and the entries about a like or a struggle
 * at `/api/quirks/journals/?quirk=`. This hook reads whichever door the entry has and
 * hands the sheet one shape for both.
 */

import { useCreateGoalJournalMutation, useGoalJournalsQuery } from '@/goals/queries';
import { useCreateQuirkJournalMutation, useQuirkJournalsQuery } from '../../queries';

/** Which entry a record or a journal belongs to: a goal, or a like or a struggle. */
export type SheetEntryRef = { kind: 'goal'; id: number } | { kind: 'quirk'; id: number };

/** One journal entry as the sheet lists it, whichever door it came through. */
export interface SheetJournalEntry {
  id: number;
  title: string;
  content: string;
  is_public: boolean;
  xp_awarded: number;
  created_at: string;
}

/** What the write form sends: the words and whether others may read them. */
export interface SheetJournalDraft {
  title: string;
  content: string;
  is_public: boolean;
}

export interface EntryJournals {
  /** The entries, newest first; undefined until they load. */
  entries: SheetJournalEntry[] | undefined;
  /** How many entries there are in all; more than `entries.length` past the first page. */
  count: number | undefined;
  isError: boolean;
  write: (draft: SheetJournalDraft, callbacks: { onSuccess: () => void }) => void;
  isWriting: boolean;
  /** The server's refusal of the last write, in its own words. */
  writeError: string | null;
}

/**
 * The journal of `entry`, asked only while `enabled` (while the entry is open). Both doors'
 * hooks are called on every render, as hooks must be; the one the entry does not use is
 * given no character and asks nothing.
 */
export function useEntryJournals(
  characterId: number,
  entry: SheetEntryRef,
  enabled: boolean
): EntryJournals {
  const isGoal = entry.kind === 'goal';
  const goalJournals = useGoalJournalsQuery(enabled && isGoal ? characterId : null, entry.id);
  const quirkJournals = useQuirkJournalsQuery(enabled && !isGoal ? characterId : null, {
    quirk: entry.id,
  });
  const writeGoal = useCreateGoalJournalMutation(characterId);
  const writeQuirk = useCreateQuirkJournalMutation(characterId);

  if (isGoal) {
    return {
      entries: goalJournals.data,
      count: goalJournals.data?.length,
      isError: goalJournals.isError,
      write: (draft, callbacks) => writeGoal.mutate({ goal: entry.id, ...draft }, callbacks),
      isWriting: writeGoal.isPending,
      writeError: writeGoal.error instanceof Error ? writeGoal.error.message : null,
    };
  }
  return {
    entries: quirkJournals.data?.results,
    count: quirkJournals.data?.count,
    isError: quirkJournals.isError,
    write: (draft, callbacks) => writeQuirk.mutate({ quirk: entry.id, ...draft }, callbacks),
    isWriting: writeQuirk.isPending,
    writeError: writeQuirk.error instanceof Error ? writeQuirk.error.message : null,
  };
}

/** A date as the record prints it: the month and the day ("Nov 26"), in the reader's zone. */
export function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}
