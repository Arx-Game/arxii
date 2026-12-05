import type { QueryClient } from '@tanstack/react-query';
import { refreshPlaceState } from '@/conditions/queries';
import { magicKeys } from '@/magic/queries';
import { refreshReveries } from '@/quirks/queries';
import { readPendingUnlinkedActionsAgain } from '@/scenes/hooks/usePendingUnlinkedActions';
import { sceneFeedSceneKey } from '@/scenes/sceneFeedCache';

/**
 * Re-read everything a scene action can have changed: a cast or a dispatched action writes a
 * feed line and a pending request, may spend anima and resonance, and leaves an action the
 * next pose carries (#2158, #5363). Every action outcome path calls this one function.
 */
export function refreshActionOutcome(
  queryClient: QueryClient,
  sceneId: string | null,
  characterId: number | null
): void {
  if (sceneId !== null) {
    queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) });
    queryClient.invalidateQueries({ queryKey: ['pending-requests', sceneId] });
    readPendingUnlinkedActionsAgain(queryClient);
  }
  refreshPlaceState(queryClient);
  // A roll may have spent a reverie or earned one (#5381).
  refreshReveries(queryClient);
  if (characterId !== null) {
    queryClient.invalidateQueries({ queryKey: magicKeys.characterAnima(characterId) });
    queryClient.invalidateQueries({ queryKey: magicKeys.characterResonanceList() });
  }
}
