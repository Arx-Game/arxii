import { useCallback } from 'react';
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { readAgain } from '@/lib/readAgain';
import { fetchPendingUnlinkedActions } from '../queries';
import type { PendingUnlinkedActionRow } from '../queries';

export type { PendingUnlinkedActionRow };

const PENDING_UNLINKED_KEY = ['scenes', 'pending-unlinked-actions'] as const;

/**
 * Read the pending actions again: an accepted pose has linked the ones it carries (#3771), and
 * a new cast or action has added one (#5363).
 */
export function readPendingUnlinkedActionsAgain(queryClient: QueryClient): void {
  readAgain(queryClient, PENDING_UNLINKED_KEY);
}

export function useRefreshPendingUnlinkedActions(): () => void {
  const queryClient = useQueryClient();
  return useCallback(() => readPendingUnlinkedActionsAgain(queryClient), [queryClient]);
}

export function usePendingUnlinkedActions(
  sceneId: string,
  personaId: number | null
): { data: PendingUnlinkedActionRow[]; isLoading: boolean } {
  const query = useQuery({
    queryKey: [...PENDING_UNLINKED_KEY, sceneId, personaId],
    queryFn: () => fetchPendingUnlinkedActions(sceneId, personaId!),
    enabled: personaId !== null,
    staleTime: 5_000,
  });

  return {
    data: query.data ?? [],
    isLoading: query.isLoading,
  };
}
