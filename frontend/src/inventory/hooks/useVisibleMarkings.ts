/**
 * Visible-markings react-query hook (#2985).
 *
 * Cache key shape:
 *   ["visible-markings", seen, observerId]
 *     — the body markings (tattoos, scars, brands) on ``seen``
 *     visible to ``observerId``, computed server-side with the same
 *     coverage/reveal/disguise rules as the look command — see
 *     ``visible_markings_for`` in ``world.forms.services.markings``.
 *
 * Mirrors ``useVisibleWornItems``: observer required for non-staff, hook
 * disabled until both ids are available.
 */

import { useQuery } from '@tanstack/react-query';
import { listVisibleMarkings, type SeenCharacter } from '../api';

export const visibleMarkingKeys = {
  all: ['visible-markings'] as const,
  list: (seen: SeenCharacter | null, observerId: number) =>
    ['visible-markings', seen, observerId] as const,
};

export function useVisibleMarkings(
  seen: SeenCharacter | undefined,
  observerId: number | undefined
) {
  return useQuery({
    queryKey: visibleMarkingKeys.list(seen ?? null, observerId ?? -1),
    queryFn: () => listVisibleMarkings(seen as SeenCharacter, observerId as number),
    enabled: seen != null && observerId != null,
    throwOnError: true,
  });
}
