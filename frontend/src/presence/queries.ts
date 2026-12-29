import { useQuery } from '@tanstack/react-query';

import { getPresence } from './api';

export const presenceKeys = {
  /** Friends are marked for one character, so each character has a list of their own. */
  forCharacter: (characterId: number | null) => ['presence', characterId] as const,
};

/** Online presence (who + where). Refetches periodically — presence changes often. */
export function usePresence(characterId: number | null) {
  return useQuery({
    queryKey: presenceKeys.forCharacter(characterId),
    queryFn: getPresence,
    staleTime: 20 * 1000,
    refetchInterval: 30 * 1000,
  });
}
