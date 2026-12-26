/**
 * Narrative API functions
 *
 * Read endpoints for the recipient's narrative messages and the
 * acknowledge action. Wave 8 adds Gemit read and broadcast endpoints.
 *
 * Uses apiFetch from @/evennia_replacements/api and BASE_URL = '/api/narrative'.
 */

import { aboutSheet } from '@/evennia_replacements/aboutSheet';
import { apiFetch, withQuery } from '@/evennia_replacements/api';
import type {
  BroadcastGemitBody,
  Gemit,
  GemitListParams,
  MyMessagesQueryParams,
  NarrativeMessageDelivery,
  PaginatedDeliveries,
  PaginatedCategoryMutes,
  PaginatedGemits,
  PaginatedMutes,
  UserCategoryMute,
  UserCategoryMuteCreateBody,
  UserStoryMute,
  UserStoryMuteCreateBody,
} from './types';

const BASE_URL = '/api/narrative';

export async function getMyMessages(
  characterId: number,
  params?: MyMessagesQueryParams
): Promise<PaginatedDeliveries> {
  const search = new URLSearchParams();
  if (params?.category) search.set('category', params.category);
  if (params?.acknowledged !== undefined) {
    search.set('acknowledged', String(params.acknowledged));
  }
  if (params?.page) search.set('page', String(params.page));
  const qs = search.toString();
  const res = await apiFetch(aboutSheet(withQuery(`${BASE_URL}/my-messages/`, qs), characterId));
  if (!res.ok) {
    throw new Error('Failed to load narrative messages');
  }
  return res.json() as Promise<PaginatedDeliveries>;
}

export async function acknowledgeDelivery(deliveryId: number): Promise<NarrativeMessageDelivery> {
  const res = await apiFetch(`${BASE_URL}/deliveries/${deliveryId}/acknowledge/`, {
    method: 'POST',
  });
  if (!res.ok) {
    throw new Error('Failed to acknowledge message');
  }
  return res.json() as Promise<NarrativeMessageDelivery>;
}

// ---------------------------------------------------------------------------
// Gemit endpoints (Wave 8)
// ---------------------------------------------------------------------------

/**
 * GET /api/narrative/gemits/
 * Paginated public read of broadcast gemits.
 * Optional filters: related_era, related_story, page.
 */
export async function getGemits(params?: GemitListParams): Promise<PaginatedGemits> {
  const search = new URLSearchParams();
  if (params?.related_era !== undefined) search.set('related_era', String(params.related_era));
  if (params?.related_story !== undefined)
    search.set('related_story', String(params.related_story));
  if (params?.page !== undefined) search.set('page', String(params.page));
  const qs = search.toString();
  const res = await apiFetch(withQuery(`${BASE_URL}/gemits/`, qs));
  if (!res.ok) {
    throw new Error('Failed to load gemits');
  }
  return res.json() as Promise<PaginatedGemits>;
}

// ---------------------------------------------------------------------------
// UserStoryMute endpoints (Wave 9)
// ---------------------------------------------------------------------------

/**
 * GET /api/narrative/story-mutes/
 * Returns the current account's list of muted stories.
 */
export async function getStoryMutes(): Promise<PaginatedMutes> {
  const res = await apiFetch(`${BASE_URL}/story-mutes/`);
  if (!res.ok) {
    throw new Error('Failed to load story mutes');
  }
  return res.json() as Promise<PaginatedMutes>;
}

/**
 * POST /api/narrative/story-mutes/
 * Body: { story: <id> }
 * Returns 201 with the created UserStoryMute.
 */
export async function muteStory(data: UserStoryMuteCreateBody): Promise<UserStoryMute> {
  const res = await apiFetch(`${BASE_URL}/story-mutes/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = new Error('Failed to mute story') as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json() as Promise<UserStoryMute>;
}

/**
 * DELETE /api/narrative/story-mutes/{id}/
 * Removes the mute. Returns 204 No Content on success.
 */
export async function unmuteStory(muteId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/story-mutes/${muteId}/`, { method: 'DELETE' });
  if (!res.ok) {
    throw new Error(`Failed to unmute story (mute id ${muteId})`);
  }
}

// ---------------------------------------------------------------------------
// UserCategoryMute endpoints (#1522) — squelch a whole category (e.g. WEATHER)
// ---------------------------------------------------------------------------

/**
 * GET /api/narrative/category-mutes/
 * Returns the current account's list of muted narrative categories.
 */
export async function getCategoryMutes(): Promise<PaginatedCategoryMutes> {
  const res = await apiFetch(`${BASE_URL}/category-mutes/`);
  if (!res.ok) {
    throw new Error('Failed to load category mutes');
  }
  return res.json() as Promise<PaginatedCategoryMutes>;
}

/**
 * POST /api/narrative/category-mutes/
 * Body: { category: <NarrativeCategory> }
 * Returns 201 with the created UserCategoryMute.
 */
export async function muteCategory(data: UserCategoryMuteCreateBody): Promise<UserCategoryMute> {
  const res = await apiFetch(`${BASE_URL}/category-mutes/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = new Error('Failed to mute category') as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json() as Promise<UserCategoryMute>;
}

/**
 * DELETE /api/narrative/category-mutes/{id}/
 * Removes the mute. Returns 204 No Content on success.
 */
export async function unmuteCategory(muteId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/category-mutes/${muteId}/`, { method: 'DELETE' });
  if (!res.ok) {
    throw new Error(`Failed to unmute category (mute id ${muteId})`);
  }
}

/**
 * POST /api/narrative/gemits/
 * Staff-only broadcast. Returns 201 with the created Gemit.
 */
export async function broadcastGemit(data: BroadcastGemitBody): Promise<Gemit> {
  const res = await apiFetch(`${BASE_URL}/gemits/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = new Error('Failed to broadcast gemit') as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json() as Promise<Gemit>;
}
