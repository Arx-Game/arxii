/**
 * API functions for a character's likes, struggles and reveries, the journal entries about
 * a like or a struggle, and the record of each use of an entry (#5381).
 *
 * `world.quirks.views.QuirkViewSet`, `ReverieViewSet`, `QuirkJournalViewSet` and
 * `TaggedCheckViewSet` resolve the acting character from the `X-Character-ID` header
 * (`web.api.mixins.CharacterContextMixin`), as the goals endpoints do: any character the
 * account plays, so the sheet of a character names that character. Each reads the
 * character's own rows and nobody else's. A refusal arrives as a 4xx `{detail}` and is
 * thrown with the server's sentence.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { readErrorDetail } from '@/lib/errors';
import { ENTRY_LABELS } from './labels';
import type {
  CreateQuirkJournalRequest,
  CreateQuirkRequest,
  MyQuirksResponse,
  Quirk,
  QuirkJournalEntry,
  QuirkJournalFilters,
  QuirkJournalPage,
  Reveries,
  TaggedCheck,
  TaggedCheckFilters,
  TaggedCheckPage,
  UpdateQuirkRequest,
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
  const querySuffix = queryString ? `?${queryString}` : '';
  const res = await apiFetch(`/api/quirks/journals/${querySuffix}`, {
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

/** Write a new like or struggle (`POST /api/quirks/my-quirks/`). */
export async function createQuirk(characterId: number, body: CreateQuirkRequest): Promise<Quirk> {
  const res = await apiFetch('/api/quirks/my-quirks/', {
    method: 'POST',
    headers: characterHeaders(characterId),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to save');
  return res.json() as Promise<Quirk>;
}

/**
 * Change one quirk (`PATCH /api/quirks/my-quirks/{id}/`): its words, who can see it, or its
 * status (hiding it, setting it aside, making it active again).
 */
export async function updateQuirk(
  characterId: number,
  quirkId: number,
  body: UpdateQuirkRequest
): Promise<Quirk> {
  const res = await apiFetch(`/api/quirks/my-quirks/${quirkId}/`, {
    method: 'PATCH',
    headers: characterHeaders(characterId),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to save');
  return res.json() as Promise<Quirk>;
}

/**
 * Delete one quirk (`DELETE /api/quirks/my-quirks/{id}/`). The server refuses a quirk with
 * a record or a journal entry on it, and its sentence is thrown.
 */
export async function deleteQuirk(characterId: number, quirkId: number): Promise<void> {
  const res = await apiFetch(`/api/quirks/my-quirks/${quirkId}/`, {
    method: 'DELETE',
    headers: characterHeaders(characterId),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to delete');
}

/** The most uses one request reads: the server's own `max_page_size` for a record. */
const RECORD_PAGE_SIZE = 100;

/**
 * The record of one entry, newest first (`GET /api/quirks/tagged-checks/?goal=` or
 * `?quirk=`): the newest hundred, with `count` for how many uses there are in all.
 */
export async function fetchTaggedChecks(
  characterId: number,
  filters: TaggedCheckFilters
): Promise<TaggedCheckPage> {
  const query = new URLSearchParams();
  if (filters.goal != null) query.set('goal', String(filters.goal));
  if (filters.quirk != null) query.set('quirk', String(filters.quirk));
  query.set('page_size', String(RECORD_PAGE_SIZE));
  const res = await apiFetch(`/api/quirks/tagged-checks/?${query.toString()}`, {
    headers: characterHeaders(characterId),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to load the record');
  return res.json() as Promise<TaggedCheckPage>;
}

/** Write the player's note on one use (`PATCH /api/quirks/tagged-checks/{id}/`). */
export async function updateTaggedCheckNote(
  characterId: number,
  taggedCheckId: number,
  note: string
): Promise<TaggedCheck> {
  const res = await apiFetch(`/api/quirks/tagged-checks/${taggedCheckId}/`, {
    method: 'PATCH',
    headers: characterHeaders(characterId),
    body: JSON.stringify({ note }),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to save the note');
  return res.json() as Promise<TaggedCheck>;
}
