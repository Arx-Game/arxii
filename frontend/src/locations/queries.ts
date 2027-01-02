/**
 * Locations React Query hooks (#1446).
 */

import { useQuery } from '@tanstack/react-query';

import { fetchMyShips, fetchPortalDestinations } from './api';

/**
 * The requesting account's active persona's ships (owned + covenant-owned).
 *
 * `GET /api/ships/ships/` is server-scoped to the account's ACTIVE persona, so callers
 * viewing a non-active character's sheet must pass `enabled: false` — otherwise this
 * would silently fetch and render the wrong character's ships (#1446 final review).
 */
export function useMyShipsQuery(options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: ['ships', 'mine'],
    queryFn: fetchMyShips,
    enabled: options.enabled ?? true,
  });
}

/**
 * Anchors the given character could portal-travel to right now (#2222 Task 5).
 * Disabled without a character id — the room panel's `PortalsBlock` renders
 * nothing in that case (no active character puppeted). What is reachable depends on the
 * room the character stands in, so the room is part of the key (#6274).
 */
export function usePortalDestinationsQuery(characterId: number | null | undefined, roomId: number) {
  return useQuery({
    queryKey: ['locations', 'portal-destinations', characterId ?? 0, roomId],
    queryFn: () => fetchPortalDestinations(),
    enabled: characterId != null,
    staleTime: 15_000,
  });
}
