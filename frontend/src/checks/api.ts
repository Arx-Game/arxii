/**
 * REST reads for scene check invocation (#3295): the player self-check picker
 * and the GM call-for-check prompt inbox. Answer/decline/self-check/call/propose
 * themselves are REGISTRY action dispatches (`useDispatchPlayerAction`), not
 * plain POSTs here — mirrors `@/gm-adjudication/api.ts`'s split.
 */

import { apiFetch } from '@/evennia_replacements/api';
import type { RollBreakdown } from '@/combat/components/RollBreakdownCard';
import type {
  CheckCallPreview,
  CheckCallTargetEntry,
  CheckCardData,
  CheckCardModifier,
  GMWord,
  PlayerCheckTypeEntry,
} from './types';

async function throwOnBadResponse(res: Response, fallbackMessage: string): Promise<void> {
  if (res.ok) return;
  throw new Error(fallbackMessage);
}

/**
 * The player-facing check catalog browse (GET /api/checks/player-check-types/).
 * `characterId`, when given, additionally surfaces that character's own
 * synthesized magic CheckType row (never another character's).
 */
export async function getPlayerCheckTypeCatalog(
  search?: string,
  characterId?: number | null
): Promise<PlayerCheckTypeEntry[]> {
  const params = new URLSearchParams({ page_size: '50' });
  if (search) params.set('search', search);
  if (characterId != null) params.set('character_id', String(characterId));
  const res = await apiFetch(`/api/checks/player-check-types/?${params.toString()}`);
  await throwOnBadResponse(res, 'Failed to load the check catalog');
  const data = (await res.json()) as { results?: PlayerCheckTypeEntry[] };
  return data.results ?? [];
}

/**
 * The requesting player's pending `CheckCall` prompt(s) (#3295).
 * GET /api/checks/check-call-targets/ — bare array, `pagination_class = None`.
 */
export async function fetchMyCheckCalls(): Promise<CheckCallTargetEntry[]> {
  const res = await apiFetch('/api/checks/check-call-targets/');
  await throwOnBadResponse(res, 'Failed to load pending check calls');
  return (await res.json()) as CheckCallTargetEntry[];
}

export interface CheckCardParams {
  check_type: number;
  difficulty: string;
  character_id: number;
  scene?: number;
}

export interface CheckCallPreviewParams {
  check_type: number;
  difficulty: string;
  scene?: number;
  targets: number[];
}

/** GET /api/checks/consequence-outcomes/<id>/: one roll as its roller reads it. */
export interface CheckOutcomeDetail {
  id: number;
  /** Empty for everyone but the roller and staff. */
  modifiers: CheckCardModifier[];
  roll_breakdown: RollBreakdown | null;
}

/** GET /api/checks/card/: what a roll can do before it is made. */
export async function fetchCheckCard(params: CheckCardParams): Promise<CheckCardData> {
  const query = new URLSearchParams({
    check_type: String(params.check_type),
    difficulty: params.difficulty,
    character_id: String(params.character_id),
  });
  if (params.scene !== undefined) query.set('scene', String(params.scene));
  const res = await apiFetch(`/api/checks/card/?${query.toString()}`);
  await throwOnBadResponse(res, 'Failed to load the check card');
  return (await res.json()) as CheckCardData;
}

/** GET /api/checks/difficulty-words/: the GM's words with the gap each one measures. */
export async function fetchDifficultyWords(): Promise<GMWord[]> {
  const res = await apiFetch('/api/checks/difficulty-words/');
  await throwOnBadResponse(res, 'Failed to load the difficulty words');
  return (await res.json()) as GMWord[];
}

/** GET /api/checks/call-preview/: the word and gap each called roller will see. */
export async function fetchCheckCallPreview(
  params: CheckCallPreviewParams
): Promise<CheckCallPreview> {
  const query = new URLSearchParams({
    check_type: String(params.check_type),
    difficulty: params.difficulty,
  });
  if (params.scene !== undefined) query.set('scene', String(params.scene));
  params.targets.forEach((target) => query.append('targets', String(target)));
  const res = await apiFetch(`/api/checks/call-preview/?${query.toString()}`);
  await throwOnBadResponse(res, 'Failed to load the call preview');
  return (await res.json()) as CheckCallPreview;
}

/** GET /api/checks/consequence-outcomes/<id>/ */
export async function fetchCheckOutcome(id: number): Promise<CheckOutcomeDetail> {
  const res = await apiFetch(`/api/checks/consequence-outcomes/${id}/`);
  await throwOnBadResponse(res, 'Failed to load the roll');
  return (await res.json()) as CheckOutcomeDetail;
}
