/**
 * API functions for the active character's likes, struggles and reveries (#5381).
 *
 * `world.quirks.views.QuirkViewSet` and `ReverieViewSet` resolve the acting character from
 * the `X-Character-ID` header (`web.api.mixins.CharacterContextMixin`), as the goals
 * endpoints do. Both read the character's own rows and nobody else's.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { readErrorDetail } from '@/lib/errors';
import { ENTRY_LABELS } from './labels';
import type { MyQuirksResponse, Reveries } from './types';

function characterHeaders(characterId: number): HeadersInit {
  return { 'X-Character-ID': String(characterId) };
}

/** Every like and struggle the character holds, whatever its status. */
export async function fetchMyQuirks(characterId: number): Promise<MyQuirksResponse> {
  const res = await apiFetch('/api/quirks/my-quirks/', { headers: characterHeaders(characterId) });
  if (!res.ok) {
    const { like, struggle } = ENTRY_LABELS;
    await readErrorDetail(res, `Failed to load ${like.manyLower} and ${struggle.manyLower}`);
  }
  return res.json() as Promise<MyQuirksResponse>;
}

/** How many reveries the character holds and the most they may hold. */
export async function fetchReveries(characterId: number): Promise<Reveries> {
  const res = await apiFetch('/api/quirks/reveries/', { headers: characterHeaders(characterId) });
  if (!res.ok) await readErrorDetail(res, 'Failed to load reveries');
  return res.json() as Promise<Reveries>;
}
