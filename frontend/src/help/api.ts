/**
 * Help entries API (#5346). Reads are open to any signed-in account. Every write is
 * refused by the server unless the account is staff; nothing here can delete.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';
import type { PaginatedResponse } from '@/shared/types';
import type { HelpEntryDetail, HelpEntryWrite, HelpIndexEntry, TextVersion } from './types';

const HELP_URL = '/api/help/entries';
const COPY_URL = '/api/character-creation/copy';
const JSON_HEADERS = { 'Content-Type': 'application/json' };

/** Every entry the account may read, following the list's pages. */
export async function fetchHelpIndex(): Promise<HelpIndexEntry[]> {
  const entries: HelpIndexEntry[] = [];
  let url: string | null = `${HELP_URL}/?page_size=200`;
  while (url) {
    const res = await apiFetch(url);
    if (!res.ok) {
      await throwApiError(res, 'Failed to load help');
    }
    const page: PaginatedResponse<HelpIndexEntry> = await res.json();
    entries.push(...page.results);
    url = page.next ? page.next.replace(/^https?:\/\/[^/]+/, '') : null;
  }
  return entries;
}

export async function fetchHelpEntry(id: number): Promise<HelpEntryDetail> {
  const res = await apiFetch(`${HELP_URL}/${id}/`);
  if (!res.ok) {
    await throwApiError(res, 'Failed to load the help entry');
  }
  return res.json();
}

/** Create an entry (`id` null) or change one's words. Staff only. */
export async function saveHelpEntry(
  id: number | null,
  body: HelpEntryWrite
): Promise<HelpEntryDetail> {
  const res = await apiFetch(id === null ? `${HELP_URL}/` : `${HELP_URL}/${id}/`, {
    method: id === null ? 'POST' : 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await throwApiError(res, 'The help entry was not saved');
  }
  return res.json();
}

export async function fetchHelpVersions(id: number): Promise<TextVersion[]> {
  const res = await apiFetch(`${HELP_URL}/${id}/versions/`);
  if (!res.ok) {
    await throwApiError(res, 'Failed to load earlier versions');
  }
  return res.json();
}

export async function restoreHelpVersion(id: number, version: number): Promise<HelpEntryDetail> {
  const res = await apiFetch(`${HELP_URL}/${id}/restore/`, {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ version }),
  });
  if (!res.ok) {
    await throwApiError(res, 'The earlier version was not restored');
  }
  return res.json();
}

/**
 * Save the words for one key of character creation copy. Staff only.
 * `previousText` is what the page showed when the key has no saved row yet, so a
 * reworded heading keeps its help entry.
 */
export async function saveCGCopy(key: string, text: string, previousText: string): Promise<void> {
  const res = await apiFetch(`${COPY_URL}/${key}/`, {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify({ text, previous_text: previousText }),
  });
  if (!res.ok) {
    await throwApiError(res, 'The text was not saved');
  }
}

export async function fetchCGCopyVersions(key: string): Promise<TextVersion[]> {
  const res = await apiFetch(`${COPY_URL}/${key}/versions/`);
  if (!res.ok) {
    await throwApiError(res, 'Failed to load earlier versions');
  }
  return res.json();
}

export async function restoreCGCopyVersion(key: string, version: number): Promise<void> {
  const res = await apiFetch(`${COPY_URL}/${key}/restore/`, {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ version }),
  });
  if (!res.ok) {
    await throwApiError(res, 'The earlier version was not restored');
  }
}
