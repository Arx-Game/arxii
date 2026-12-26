import { useQueryClient, type Query } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useStore } from 'react-redux';

import type { AccountData } from '@/evennia_replacements/types';
import { keptAnswersAreForAnother } from '@/queryClient';
import { readTabIdentity } from './browsingIdentity';
import { useAppSelector } from './hooks';
import { selectBrowsingEntryId } from './gameSlice';
import type { RootState } from './store';

function savedEntryId(state: RootState): number | null {
  return state.auth.account?.selected_entry?.id ?? null;
}

/**
 * Every kept answer but the account's. That one says which character is saved, and the
 * mutation that saves a choice reads it again itself once the server has it; read any
 * sooner it still names the old character, and a cleared tab would take it back.
 */
function asksAsACharacter(query: Query): boolean {
  return !(query.queryKey.length === 1 && query.queryKey[0] === 'account');
}

/**
 * Asks the server again for everything when the tab changes its character (#5831).
 * `apiFetch` names that character on every request, so an answer kept under a key
 * without it belongs to whoever played the tab before. No key has to say so itself.
 *
 * Two steps, because of when each can run. At the change, before anything renders:
 * drop the requests still out (they named the old character) and mark every answer
 * old. After the render, when each list has moved to its new key: ask again for
 * what is on the screen. A list already asking under its new key is left to finish.
 *
 * A tab that cleared its character names none, and the server then answers for the
 * account's saved one. So a list that shows something is asked for again only once
 * the account says that none is saved; asked before that, it would get the old
 * character back. A list with nothing to show yet is asked at once, so that a save
 * that fails cannot leave it loading for good.
 *
 * Call it once, above every query, and before anything that seeds the identity.
 */
export function useRefetchOnCharacterSwitch(): void {
  const store = useStore<RootState>();
  const queryClient = useQueryClient();
  const entryId = useAppSelector((state) => selectBrowsingEntryId(state));

  useEffect(() => {
    let shown = selectBrowsingEntryId(store.getState());
    // The character the requests so far were answered for. Unknown in a tab that has
    // stored none: the server then answers for the account's saved one.
    let asked: number | null | undefined = shown ?? readTabIdentity()?.entryId;
    let saved = savedEntryId(store.getState());

    const drop = () => void queryClient.cancelQueries({ predicate: asksAsACharacter });
    // A refusal kept for a page that is not on the screen was for the old character, and a
    // page that throws its errors would show it to the new one without asking.
    const forgetRefusals = () =>
      queryClient.removeQueries({
        type: 'inactive',
        predicate: (query) => asksAsACharacter(query) && query.state.status === 'error',
      });
    const markOld = (refetchType: 'none' | 'active') => {
      keptAnswersAreForAnother();
      void queryClient.invalidateQueries({ predicate: asksAsACharacter, refetchType });
    };

    return store.subscribe(() => {
      const state = store.getState();
      const savedBefore = saved;
      saved = savedEntryId(state);
      // The server has saved "no character" for a tab that names none.
      if (asked === null && savedBefore !== null && saved === null && state.auth.account) {
        drop();
        markOld('active');
      }

      // Leaving the world empties the slice, but the tab keeps its stored character and
      // its requests still name it: that is no switch.
      const next = selectBrowsingEntryId(state) ?? readTabIdentity()?.entryId ?? null;
      if (next === shown) return;
      shown = next;
      if (asked === undefined) {
        const account = queryClient.getQueryData<AccountData | null>(['account']);
        asked = account?.selected_entry?.id;
      }
      // The first character of a tab is no switch.
      if (next === asked) return;
      asked = next;
      drop();
      forgetRefusals();
      markOld('none');
    });
  }, [store, queryClient]);

  useEffect(() => {
    // Cleared, and the server has not saved that yet: the subscriber asks when it has.
    const unsaved = entryId === null && savedEntryId(store.getState()) !== null;
    void queryClient.refetchQueries(
      {
        type: 'active',
        predicate: (query) =>
          asksAsACharacter(query) &&
          query.state.isInvalidated &&
          (!unsaved || query.state.data === undefined),
      },
      { cancelRefetch: false }
    );
  }, [entryId, store, queryClient]);
}
