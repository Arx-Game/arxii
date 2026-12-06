/**
 * API functions for the active character's likes, struggles and reveries, and the journal
 * entries about a like or a struggle (#5381).
 *
 * `world.quirks.views.QuirkViewSet`, `ReverieViewSet` and `QuirkJournalViewSet` resolve the
 * acting character from the `X-Character-ID` header
 * (`web.api.mixins.CharacterContextMixin`), as the goals endpoints do. Each reads the
 * character's own rows and nobody else's.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { readErrorDetail } from '@/lib/errors';
import { ENTRY_LABELS } from './labels';
import type {
  CreateQuirkJournalRequest,
  MyQuirksResponse,
  QuirkJournalEntry,
  QuirkJournalFilters,
  QuirkJournalPage,
  Reveries,
} from './types';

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

/**
 * One page of the journal entries the character has written about its likes and struggles,
 * newest first; `filters` narrows it to one quirk or one kind.
 */
export async function fetchQuirkJournals(
  characterId: number,
  filters: QuirkJournalFilters = {}
): Promise<QuirkJournalPage> {
  const query = new URLSearchParams();
  if (filters.quirk != null) query.set('quirk', String(filters.quirk));
  if (filters.kind != null) query.set('kind', filters.kind);
  if (filters.page != null) query.set('page', String(filters.page));
  const queryString = query.toString();
  const res = await apiFetch(`/api/quirks/journals/${queryString ? `?${queryString}` : ''}`, {
    headers: characterHeaders(characterId),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to load journal entries');
  return res.json() as Promise<QuirkJournalPage>;
}

/**
 * Write a journal entry about one of the character's own likes or struggles. A refusal
 * arrives as a 4xx `{detail}` and is thrown with the server's sentence.
 */
export async function createQuirkJournalEntry(
  characterId: number,
  body: CreateQuirkJournalRequest
): Promise<QuirkJournalEntry> {
  const res = await apiFetch('/api/quirks/journals/', {
    method: 'POST',
    headers: characterHeaders(characterId),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to save the journal entry');
  return res.json() as Promise<QuirkJournalEntry>;
}
