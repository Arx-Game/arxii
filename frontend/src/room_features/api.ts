/**
 * Room-features API client (#3011) — the player-facing trap read surface.
 *
 * Reads `GET /api/room-features/traps/` — armed traps the acting character (the tab's
 * `X-Character-ID`) can currently see in their own room (not-hidden, or already in
 * that character's own `detected_by`; see `RoomTrapViewSet` for the full leak
 * table). Not paginated — a room's trap count is naturally small (unlike
 * `fetchPortalDestinations`'s paginated network-wide anchor list), so this
 * reads a plain array.
 */

import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';

export type RoomTrap = components['schemas']['Trap'];

/** Fetch the armed traps visible to the acting character in their current room. */
export async function fetchRoomTraps(): Promise<RoomTrap[]> {
  const res = await apiFetch('/api/room-features/traps/');
  if (!res.ok) throw new Error('Failed to load room traps');
  return (await res.json()) as RoomTrap[];
}
