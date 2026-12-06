/**
 * React Query hooks for a character's likes, struggles and reveries, the journal entries
 * about a like or a struggle, and the record of each use of an entry (#5381).
 */

import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import {
  createQuirk,
  createQuirkJournalEntry,
  deleteQuirk,
  fetchMyQuirks,
  fetchQuirkJournals,
  fetchReveries,
  fetchTaggedChecks,
  updateQuirk,
  updateTaggedCheckNote,
} from './api';
import type {
  CreateQuirkJournalRequest,
  CreateQuirkRequest,
  QuirkJournalFilters,
  TaggedCheckFilters,
  UpdateQuirkRequest,
} from './types';

export const quirkKeys = {
  mine: (characterId: number) => ['my-quirks', characterId] as const,
  reveriesAll: () => ['reveries'] as const,
  reveries: (characterId: number) => ['reveries', characterId] as const,
  journalsAll: (characterId: number) => ['quirk-journals', characterId] as const,
  journals: (characterId: number, filters: QuirkJournalFilters) =>
    [
      'quirk-journals',
      characterId,
      filters.quirk ?? null,
      filters.kind ?? null,
      filters.page ?? 1,
    ] as const,
  recordsAll: (characterId: number) => ['tagged-checks', characterId] as const,
  record: (characterId: number, filters: TaggedCheckFilters) =>
    ['tagged-checks', characterId, filters.goal ?? null, filters.quirk ?? null] as const,
};

/** The character's own likes and struggles; nothing is asked while no character is known. */
export function useMyQuirksQuery(characterId: number | null) {
  return useQuery({
    queryKey: quirkKeys.mine(characterId ?? 0),
    queryFn: () => fetchMyQuirks(characterId as number),
    enabled: characterId !== null && characterId > 0,
  });
}

/**
 * The reveries the character holds and their limit. A roll that resolves later (a target's
 * answer, a combat round) spends or earns one without this client hearing of it, so each
 * set-up that opens reads the numbers again.
 */
export function useReveriesQuery(characterId: number | null, enabled = true) {
  return useQuery({
    queryKey: quirkKeys.reveries(characterId ?? 0),
    queryFn: () => fetchReveries(characterId as number),
    enabled: enabled && characterId !== null && characterId > 0,
    staleTime: 0,
  });
}

/**
 * Read the reveries again after a roll: a roll may have spent one, and a roll about a like
 * or a struggle that succeeds may have earned one. A set-up that is not mounted fetches
 * nothing.
 */
export function refreshReveries(queryClient: QueryClient): void {
  queryClient.invalidateQueries({ queryKey: quirkKeys.reveriesAll() });
}

/**
 * One page of the journal entries the character has written about its likes and struggles,
 * newest first. `filters.quirk` gives the entries about one quirk, which is what a quirk's
 * own page lists; nothing is asked while no character is known.
 */
export function useQuirkJournalsQuery(
  characterId: number | null,
  filters: QuirkJournalFilters = {}
) {
  return useQuery({
    queryKey: quirkKeys.journals(characterId ?? 0, filters),
    queryFn: () => fetchQuirkJournals(characterId as number, filters),
    enabled: characterId !== null && characterId > 0,
  });
}

/**
 * Write a journal entry about one of the character's likes or struggles
 * (`POST /api/quirks/journals/`). The entry answers with its own `xp_awarded`: the first few
 * entries of a game week are paid, counted together with the goal entries.
 */
export function useCreateQuirkJournalMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateQuirkJournalRequest) => createQuirkJournalEntry(characterId, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: quirkKeys.journalsAll(characterId) });
      // A quirk with an entry about it can no longer be deleted.
      queryClient.invalidateQueries({ queryKey: quirkKeys.mine(characterId) });
      queryClient.invalidateQueries({ queryKey: ['account-progression'] });
    },
  });
}

/**
 * A change to the character's quirks is read again everywhere they show: the list itself
 * and the sheet, whose payload carries them for the owner and, for a well known entry, for
 * everyone else.
 */
function refreshQuirks(queryClient: QueryClient, characterId: number): void {
  queryClient.invalidateQueries({ queryKey: quirkKeys.mine(characterId) });
  queryClient.invalidateQueries({ queryKey: ['character-sheets'] });
}

/** Write a new like or struggle (`POST /api/quirks/my-quirks/`). */
export function useCreateQuirkMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateQuirkRequest) => createQuirk(characterId, body),
    onSuccess: () => refreshQuirks(queryClient, characterId),
  });
}

/**
 * Change one quirk (`PATCH /api/quirks/my-quirks/{id}/`): its words, who can see it, or
 * its status.
 */
export function useUpdateQuirkMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ quirkId, body }: { quirkId: number; body: UpdateQuirkRequest }) =>
      updateQuirk(characterId, quirkId, body),
    onSuccess: () => refreshQuirks(queryClient, characterId),
  });
}

/** Delete one quirk; the server refuses one with a record or a journal entry on it. */
export function useDeleteQuirkMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (quirkId: number) => deleteQuirk(characterId, quirkId),
    onSuccess: () => refreshQuirks(queryClient, characterId),
  });
}

/**
 * The record of one entry: each time the goal, the like or the struggle was named on a
 * roll or on an interaction, newest first. Asked only while `enabled`, which is while the
 * entry is open (or hidden, where the row reads how many uses it has).
 */
export function useTaggedChecksQuery(
  characterId: number | null,
  filters: TaggedCheckFilters,
  enabled = true
) {
  return useQuery({
    queryKey: quirkKeys.record(characterId ?? 0, filters),
    queryFn: () => fetchTaggedChecks(characterId as number, filters),
    enabled: enabled && characterId !== null && characterId > 0,
  });
}

/** Write the player's note on one use (`PATCH /api/quirks/tagged-checks/{id}/`). */
export function useTaggedCheckNoteMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ taggedCheckId, note }: { taggedCheckId: number; note: string }) =>
      updateTaggedCheckNote(characterId, taggedCheckId, note),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: quirkKeys.recordsAll(characterId) });
    },
  });
}
