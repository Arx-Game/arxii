/**
 * Comfort API client (#1522).
 *
 * Plain async fetchers — React Query hooks live in queries.ts. Mirrors the weather/conditions
 * read pattern, but comfort is personal: a thin GET that returns how uncomfortable the active
 * character is in their current room, and why.
 */

import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';

export type CharacterComfort = components['schemas']['CharacterComfort'];

/**
 * Fetch the acting character's comfort readout (the server reads the tab's `X-Character-ID`).
 * GET /api/locations/comfort/
 */
export async function fetchCharacterComfort(): Promise<CharacterComfort> {
  const res = await apiFetch('/api/locations/comfort/');
  if (!res.ok) throw new Error('Failed to load comfort');
  return res.json() as Promise<CharacterComfort>;
}
