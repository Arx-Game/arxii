/**
 * Player<->player negotiated trade React Query hooks (#2990).
 */

import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { inventoryKeys } from '@/inventory/hooks/useInventory';
import { readAgain } from '@/lib/readAgain';
import * as api from './api';

export const tradeKeys = {
  all: ['trade-sessions'] as const,
  /** `characterId` splits the cache; the server reads the tab's `X-Character-ID`. */
  open: (characterId: number | null) => [...tradeKeys.all, 'open', characterId] as const,
  /** Split the same way: which side is the viewer's depends on who reads it. */
  detail: (sessionId: number, characterId: number) =>
    [...tradeKeys.all, 'detail', sessionId, characterId] as const,
};

/** Read again all that a finished swap moved: the things held, the things worn, the purse. */
export function readSwapAgain(queryClient: QueryClient): void {
  readAgain(queryClient, inventoryKeys.all);
  readAgain(queryClient, ['equipped']);
  readAgain(queryClient, ['status', 'purse']);
}

/** The character's open trades. A `trade_state` frame refetches them (#5758). */
export function useOpenTradeSessions(characterId: number | null) {
  return useQuery({
    queryKey: tradeKeys.open(characterId),
    queryFn: api.getOpenTradeSessions,
    enabled: characterId !== null,
  });
}

/** One trade session. A `trade_state` frame refetches it for both sides (#5758). */
export function useTradeSession(sessionId: number, characterId: number) {
  return useQuery({
    queryKey: tradeKeys.detail(sessionId, characterId),
    queryFn: () => api.getTradeSession(sessionId),
  });
}

/** This side's own change: the frame reports it too, unless the socket is down. */
function useInvalidateTrade() {
  const qc = useQueryClient();
  return () => readAgain(qc, tradeKeys.all);
}

export function useProposeTrade(actorCharacterId: number) {
  const invalidate = useInvalidateTrade();
  return useMutation({
    mutationFn: (targetPersonaId: number) => api.proposeTrade(actorCharacterId, targetPersonaId),
    onSuccess: invalidate,
  });
}

export function useAcceptTrade(actorCharacterId: number, sessionId: number) {
  const invalidate = useInvalidateTrade();
  return useMutation({
    mutationFn: () => api.acceptTrade(actorCharacterId, sessionId),
    onSuccess: invalidate,
  });
}

export function useStageTradeItem(actorCharacterId: number, sessionId: number) {
  const invalidate = useInvalidateTrade();
  return useMutation({
    mutationFn: (itemGameObjectId: number) =>
      api.stageTradeItem(actorCharacterId, sessionId, itemGameObjectId),
    onSuccess: invalidate,
  });
}

export function useUnstageTradeItem(actorCharacterId: number) {
  const invalidate = useInvalidateTrade();
  return useMutation({
    mutationFn: (stakeId: number) => api.unstageTradeItem(actorCharacterId, stakeId),
    onSuccess: invalidate,
  });
}

export function useSetTradeCoin(actorCharacterId: number, sessionId: number) {
  const invalidate = useInvalidateTrade();
  return useMutation({
    mutationFn: (amount: number) => api.setTradeCoin(actorCharacterId, sessionId, amount),
    onSuccess: invalidate,
  });
}

export function useConfirmTrade(actorCharacterId: number, sessionId: number) {
  const qc = useQueryClient();
  const invalidate = useInvalidateTrade();
  return useMutation({
    mutationFn: () => api.confirmTrade(actorCharacterId, sessionId),
    onSuccess: ({ completed }) => {
      invalidate();
      if (completed) readSwapAgain(qc);
    },
  });
}

export function useCancelTrade(actorCharacterId: number, sessionId: number) {
  const invalidate = useInvalidateTrade();
  return useMutation({
    mutationFn: () => api.cancelTrade(actorCharacterId, sessionId),
    onSuccess: invalidate,
  });
}
