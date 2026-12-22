/**
 * The card editor's API (#5654). Every route here is staff only, reads included: the
 * server refuses anyone else, and nothing here can delete or create a row.
 */

import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';
import { throwApiError } from '@/lib/errors';
import type { TextVersion } from './types';

/** A card's name and description, and the targets of its effects with their words. */
export type CardWords = components['schemas']['CardWords'];
/** One effect's target: the words on its line and its hover text. */
export type TargetWords = components['schemas']['TargetWords'];

const CARD_URL = '/api/distinctions/card-words';
const TARGET_URL = '/api/mechanics/target-words';
const JSON_HEADERS = { 'Content-Type': 'application/json' };

async function send<T>(url: string, method: 'PUT' | 'POST', body: object, failed: string) {
  const res = await apiFetch(url, { method, headers: JSON_HEADERS, body: JSON.stringify(body) });
  if (!res.ok) {
    await throwApiError(res, failed);
  }
  return (await res.json()) as T;
}

async function read<T>(url: string, failed: string): Promise<T> {
  const res = await apiFetch(url);
  if (!res.ok) {
    await throwApiError(res, failed);
  }
  return res.json();
}

export function fetchCardWords(distinctionId: number): Promise<CardWords> {
  return read(`${CARD_URL}/${distinctionId}/`, 'Failed to load the card');
}

export function saveCardWords(
  distinctionId: number,
  body: { name: string; description: string }
): Promise<CardWords> {
  return send(`${CARD_URL}/${distinctionId}/`, 'PUT', body, 'The card was not saved');
}

export function fetchCardWordVersions(distinctionId: number): Promise<TextVersion[]> {
  return read(`${CARD_URL}/${distinctionId}/versions/`, 'Failed to load earlier versions');
}

export function restoreCardWordVersion(distinctionId: number, version: number): Promise<CardWords> {
  return send(
    `${CARD_URL}/${distinctionId}/restore/`,
    'POST',
    { version },
    'The earlier version was not restored'
  );
}

export function saveTargetWords(
  targetId: number,
  body: { player_words: string; description?: string }
): Promise<TargetWords> {
  return send(`${TARGET_URL}/${targetId}/`, 'PUT', body, 'The effect was not saved');
}

export function fetchTargetWordVersions(targetId: number): Promise<TextVersion[]> {
  return read(`${TARGET_URL}/${targetId}/versions/`, 'Failed to load earlier versions');
}

export function restoreTargetWordVersion(targetId: number, version: number): Promise<TargetWords> {
  return send(
    `${TARGET_URL}/${targetId}/restore/`,
    'POST',
    { version },
    'The earlier version was not restored'
  );
}
