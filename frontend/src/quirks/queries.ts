/**
 * React Query hooks for the active character's likes, struggles and reveries (#5381).
 */

import { useQuery, type QueryClient } from '@tanstack/react-query';
import { fetchMyQuirks, fetchReveries } from './api';

export const quirkKeys = {
  mine: (characterId: number) => ['my-quirks', characterId] as const,
  reveriesAll: () => ['reveries'] as const,
  reveries: (characterId: number) => ['reveries', characterId] as const,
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
