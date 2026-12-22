/**
 * React Query hooks for scene check invocation (#3295).
 */

import { useQuery } from '@tanstack/react-query';
import * as api from './api';

export const sceneCheckKeys = {
  all: ['scene-checks'] as const,
  playerCheckTypes: (search: string, characterId: number | null) =>
    [...sceneCheckKeys.all, 'player-check-types', search, characterId] as const,
  myCheckCalls: () => [...sceneCheckKeys.all, 'my-check-calls'] as const,
  card: (params: api.CheckCardParams, characterId: number | null) =>
    [...sceneCheckKeys.all, 'card', params, characterId] as const,
  difficultyWords: () => [...sceneCheckKeys.all, 'difficulty-words'] as const,
  callPreview: (params: api.CheckCallPreviewParams) =>
    [...sceneCheckKeys.all, 'call-preview', params] as const,
  outcome: (id: number) => [...sceneCheckKeys.all, 'outcome', id] as const,
};

/**
 * Enabled only while the picker is open — mirrors `useCheckTypeCatalog`. `characterId` splits
 * the cache per character and is not sent; the server reads `X-Character-ID`.
 */
export function usePlayerCheckTypeCatalog(
  search: string,
  characterId: number | null,
  enabled: boolean
) {
  return useQuery({
    queryKey: sceneCheckKeys.playerCheckTypes(search, characterId),
    queryFn: () => api.getPlayerCheckTypeCatalog(search),
    enabled,
    staleTime: 30_000,
  });
}

/**
 * Poll the requesting player's pending check-call prompt(s) (#3295).
 * Mirrors `useSummonOfferInbox` — 15s poll so an incoming call appears
 * without a manual refresh.
 */
export function useMyCheckCalls(options: { enabled?: boolean } = {}) {
  const { enabled = true } = options;
  return useQuery({
    queryKey: sceneCheckKeys.myCheckCalls(),
    queryFn: () => api.fetchMyCheckCalls(),
    enabled,
    refetchInterval: 15_000,
    staleTime: 10_000,
  });
}

/**
 * The check card for one check and difficulty, for the character this tab plays.
 * `characterId` splits the cache per character and is not sent; nothing is read without one.
 */
export function useCheckCard(
  params: api.CheckCardParams,
  characterId: number | null,
  enabled = true
) {
  return useQuery({
    queryKey: sceneCheckKeys.card(params, characterId),
    queryFn: () => api.fetchCheckCard(params),
    enabled: enabled && characterId !== null,
    staleTime: 30_000,
  });
}

/** The GM's difficulty words and their gaps; they change only when staff edit a chart. */
export function useDifficultyWords(enabled = true) {
  return useQuery({
    queryKey: sceneCheckKeys.difficultyWords(),
    queryFn: () => api.fetchDifficultyWords(),
    enabled,
    staleTime: 5 * 60_000,
  });
}

/** What each called roller will see for a check and a difficulty word. */
export function useCheckCallPreview(params: api.CheckCallPreviewParams, enabled = true) {
  return useQuery({
    queryKey: sceneCheckKeys.callPreview(params),
    queryFn: () => api.fetchCheckCallPreview(params),
    enabled,
    staleTime: 30_000,
  });
}

/** One recorded roll with the roller's own modifier list. */
export function useCheckOutcome(id: number, enabled = true) {
  return useQuery({
    queryKey: sceneCheckKeys.outcome(id),
    queryFn: () => api.fetchCheckOutcome(id),
    enabled,
    staleTime: 60_000,
  });
}
