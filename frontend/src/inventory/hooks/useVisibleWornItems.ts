/**
 * Visible-worn-items react-query hook.
 *
 * Cache key shape:
 *   ["visible-worn", seen, observerId]
 *     — slim list of currently-visible worn items on ``seen`` as
 *     seen by ``observerId`` (one of the requester's own characters).
 *
 * Used by ``CharacterFocusView`` when the player drills into a character
 * from the right-sidebar focus stack. The list is computed server-side
 * with the same visibility rules as the look command (concealing layers
 * hide items beneath them) — see ``visible_worn_items_for`` in
 * ``world.items.services.appearance``.
 *
 * ``observerId`` (the tab's own character) is not sent: the server reads the
 * tab's character from ``X-Character-ID``. It splits the cache per character
 * and keeps the hook disabled until the tab's character is known; the
 * backend enforces same-room / self-look permissions.
 */

import { useQuery } from '@tanstack/react-query';
import { listVisibleWornItems, type SeenCharacter } from '../api';

export const visibleWornKeys = {
  all: ['visible-worn'] as const,
  list: (seen: SeenCharacter | null, observerId: number) =>
    ['visible-worn', seen, observerId] as const,
};

export function useVisibleWornItems(
  seen: SeenCharacter | undefined,
  observerId: number | undefined
) {
  return useQuery({
    queryKey: visibleWornKeys.list(seen ?? null, observerId ?? -1),
    queryFn: () => listVisibleWornItems(seen as SeenCharacter),
    enabled: seen != null && observerId != null,
    throwOnError: true,
  });
}
