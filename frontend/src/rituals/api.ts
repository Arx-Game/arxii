/**
 * Rituals API functions
 *
 * Covers RitualViewSet (/api/magic/rituals/) and RitualPerformView
 * (/api/magic/rituals/perform/) from the Soul Tether backend (Phase 1).
 *
 * Also covers RitualSessionViewSet (/api/magic/rituals/sessions/) from the
 * Covenants Slice B backend (Phase 8).
 *
 * Uses apiFetch from @/evennia_replacements/api.
 */

import { aboutSheet } from '@/evennia_replacements/aboutSheet';
import { apiFetch } from '@/evennia_replacements/api';
import { ApiError, readErrorDetail, throwApiError } from '@/lib/errors';
import type {
  PerformRitualRequest,
  PerformRitualResponse,
  PaginatedRitualList,
  Ritual,
} from './types';
import type { components } from '@/generated/api';

// ---------------------------------------------------------------------------
// Generated type aliases
// ---------------------------------------------------------------------------

export type RitualSessionList = components['schemas']['RitualSessionList'];
export type RitualSessionDetail = components['schemas']['RitualSessionDetail'];
// The create endpoint returns RitualSessionDetail (declared via @extend_schema
// on the view). Keep the legacy `RitualSessionDraft` name as an alias so
// callers that imported it continue to work — but resolve it to the detail
// shape so consumers see `.id` and other read fields.
export type RitualSessionDraft = components['schemas']['RitualSessionDetail'];
export type RitualSessionDraftRequest = components['schemas']['RitualSessionDraftRequest'];
export type RitualSessionAccept = components['schemas']['RitualSessionAccept'];
export type RitualSessionAcceptRequest = components['schemas']['RitualSessionAcceptRequest'];

export type AnimaRitualChoices = components['schemas']['AnimaRitualChoices'];
export type AnimaRitualResonance = components['schemas']['AnimaRitualResonance'];
export type AnimaRitualAttuned = components['schemas']['AnimaRitualAttuned'];
export type AnimaRitualEndorsement = components['schemas']['AnimaRitualEndorsement'];
export type PaginatedAnimaRitualEndorsementList =
  components['schemas']['PaginatedAnimaRitualEndorsementList'];
export type AnimaRitualDefineBody = components['schemas']['AnimaRitualDefineRequest'];
export type AnimaRitualDefined = components['schemas']['AnimaRitualDefined'];
/** Both picks, each a resonance id or null (null leaves that slot empty). */
export type AnimaRitualPicksBody = Omit<
  components['schemas']['AnimaRitualAttuneRequest'],
  'primal_resonance_id' | 'outward_resonance_id'
> & {
  primal_resonance_id: number | null;
  outward_resonance_id: number | null;
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function jsonHeaders(): HeadersInit {
  return { 'Content-Type': 'application/json' };
}

// ---------------------------------------------------------------------------
// URL constants
// ---------------------------------------------------------------------------

const RITUALS_URL = '/api/magic/rituals';
const SESSIONS_URL = '/api/magic/rituals/sessions';

// ---------------------------------------------------------------------------
// Ritual reads
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Anima ritual edit (PATCH)
// ---------------------------------------------------------------------------

/** The check part of an edit: the roll follows `stat_id` and `skill_id` (#5222). */
export interface AnimaRitualCheckConfigPatch {
  /** FK pk for traits.Trait (stat) */
  stat_id?: number;
  /** FK pk for skills.Skill; never a Magic-category skill */
  skill_id?: number;
  /** FK pk for skills.Specialization */
  specialization_id?: number | null;
  target_difficulty_level?: number;
}

export interface AnimaRitualPatchBody {
  name?: string;
  description?: string;
  narrative_prose?: string;
  check_config?: AnimaRitualCheckConfigPatch;
}

/** The sentences a refused PATCH put under `check_config`, or null when it put none. */
function checkConfigRefusal(data: unknown): string | null {
  if (!data || typeof data !== 'object') return null;
  const nested = (data as { check_config?: unknown }).check_config;
  if (!nested || typeof nested !== 'object') return null;
  const sentences = Object.values(nested).flatMap((value) =>
    Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []
  );
  return sentences.length > 0 ? sentences.join(' ') : null;
}

/**
 * PATCH /api/magic/rituals/{id}/
 *
 * Partially updates a player-authored anima ritual and its sidecar config.
 */
export async function patchRitual(id: number, body: AnimaRitualPatchBody): Promise<Ritual> {
  const res = await apiFetch(`${RITUALS_URL}/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    // A refused statistic or skill arrives nested: {check_config: {skill_id: ["..."]}}.
    const refusal = checkConfigRefusal(
      await res
        .clone()
        .json()
        .catch(() => null)
    );
    if (refusal) throw new Error(refusal);
    await throwApiError(res, 'Failed to update ritual');
  }

  return res.json() as Promise<Ritual>;
}

// ---------------------------------------------------------------------------
// Anima ritual picks and attunement (#5280)
// ---------------------------------------------------------------------------

const ANIMA_RITUAL_URL = '/api/magic/anima-ritual';
const ANIMA_ENDORSEMENTS_URL = '/api/magic/anima-ritual-endorsements';

/**
 * GET /api/magic/anima-ritual/resonances/?character_sheet=<id>
 * The resonances the named character holds for each pick, the picks now, whether they are
 * locked, and what attuning costs. Every call here names the character the ritual belongs to:
 * the sheet page that creates one may be about another character than the one this tab plays.
 */
export async function fetchAnimaRitualChoices(
  characterSheetId: number
): Promise<AnimaRitualChoices> {
  const res = await apiFetch(aboutSheet(`${ANIMA_RITUAL_URL}/resonances/`, characterSheetId));
  if (!res.ok) await throwApiError(res, 'Failed to load your ritual resonances');
  return res.json() as Promise<AnimaRitualChoices>;
}

/**
 * POST /api/magic/anima-ritual/define/?character_sheet=<id> - creates a first anima ritual for
 * free, once (#5210). A refusal is a 400 whose `detail` is a plain sentence.
 */
export async function defineAnimaRitual(
  characterSheetId: number,
  body: AnimaRitualDefineBody
): Promise<AnimaRitualDefined> {
  const res = await apiFetch(aboutSheet(`${ANIMA_RITUAL_URL}/define/`, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to create the ritual');
  return res.json() as Promise<AnimaRitualDefined>;
}

/** POST /api/magic/anima-ritual/set-up/?character_sheet=<id> - writes both picks free, once. */
export async function setUpAnimaRitual(
  characterSheetId: number,
  body: AnimaRitualPicksBody
): Promise<AnimaRitualChoices> {
  const res = await apiFetch(aboutSheet(`${ANIMA_RITUAL_URL}/set-up/`, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to set your ritual resonances');
  return res.json() as Promise<AnimaRitualChoices>;
}

/**
 * POST /api/magic/anima-ritual/attune/?character_sheet=<id> - pays to change the picks. A
 * refusal is a 400 whose `detail` is a plain sentence, which `throwApiError` carries as the
 * error message.
 */
export async function attuneAnimaRitual(
  characterSheetId: number,
  body: AnimaRitualPicksBody
): Promise<AnimaRitualAttuned> {
  const res = await apiFetch(aboutSheet(`${ANIMA_RITUAL_URL}/attune/`, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to attune your ritual');
  return res.json() as Promise<AnimaRitualAttuned>;
}

/** GET /api/magic/anima-ritual-endorsements/?scene=<id> - rituals waiting for the requester. */
export async function fetchAnimaRitualEndorsements(
  sceneId: number
): Promise<PaginatedAnimaRitualEndorsementList> {
  const res = await apiFetch(`${ANIMA_ENDORSEMENTS_URL}/?scene=${sceneId}`);
  if (!res.ok) throw new Error('Failed to load rituals waiting for your answer');
  return res.json() as Promise<PaginatedAnimaRitualEndorsementList>;
}

/** POST /api/magic/anima-ritual-endorsements/<id>/answer/ - endorse or withhold. */
export async function answerAnimaRitualEndorsement(
  id: number,
  endorse: boolean
): Promise<{ detail: string }> {
  const res = await apiFetch(`${ANIMA_ENDORSEMENTS_URL}/${id}/answer/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({ endorse }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to answer the ritual');
  return res.json() as Promise<{ detail: string }>;
}

// ---------------------------------------------------------------------------
// Ritual reads
// ---------------------------------------------------------------------------

/** Every ritual in one read: the page shows no second one, and the game has more than 20. */
export async function getRituals(): Promise<PaginatedRitualList> {
  const res = await apiFetch(`${RITUALS_URL}/?page_size=100`);
  if (!res.ok) throw new Error('Failed to load rituals');
  return res.json() as Promise<PaginatedRitualList>;
}

export async function getRitual(id: number): Promise<Ritual> {
  const res = await apiFetch(`${RITUALS_URL}/${id}/`);
  if (!res.ok) throw new Error(`Failed to load the ritual`);
  return res.json() as Promise<Ritual>;
}

// ---------------------------------------------------------------------------
// Ritual perform
// ---------------------------------------------------------------------------

/**
 * POST /api/magic/rituals/perform/?character_sheet=<id>
 * Dispatches a ritual for the character the body names (a thread's owner on its page, else
 * the tab's character), with the supplied kwargs. The character goes in the query.
 *
 * On error, parses the response body for a typed `detail` message from the backend
 * and throws it as an Error.message. Falls back to a generic message if the response
 * is not JSON or has no detail field.
 */
export async function performRitual(body: PerformRitualRequest): Promise<PerformRitualResponse> {
  const { character_sheet_id: characterSheetId, ...rest } = body;
  const res = await apiFetch(aboutSheet(`${RITUALS_URL}/perform/`, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(rest),
  });

  if (!res.ok) await throwApiError(res, 'Failed to perform ritual');

  return res.json() as Promise<PerformRitualResponse>;
}

// ---------------------------------------------------------------------------
// RitualSession reads (Covenants Slice B)
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/rituals/sessions/?as_invitee=me
 * Returns sessions where the current user is an invited participant.
 */
export async function fetchRitualSessionInbox(): Promise<RitualSessionList[]> {
  const res = await apiFetch(`${SESSIONS_URL}/?as_invitee=me`);
  if (!res.ok) throw new Error('Failed to load ritual session inbox');
  return res.json() as Promise<RitualSessionList[]>;
}

/**
 * GET /api/magic/rituals/sessions/?as_initiator=me
 * Returns sessions where the current user is the initiator.
 */
export async function fetchRitualSessionOutbox(): Promise<RitualSessionList[]> {
  const res = await apiFetch(`${SESSIONS_URL}/?as_initiator=me`);
  if (!res.ok) throw new Error('Failed to load ritual session outbox');
  return res.json() as Promise<RitualSessionList[]>;
}

/** The server deletes a session once it is performed or called off. */
export function isSessionOver(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/**
 * GET /api/magic/rituals/sessions/{id}/
 * Returns full session detail including all participants.
 */
export async function fetchRitualSessionDetail(id: number): Promise<RitualSessionDetail> {
  const res = await apiFetch(`${SESSIONS_URL}/${id}/`);
  if (!res.ok) await throwApiError(res, 'Failed to load the ritual session');
  return res.json() as Promise<RitualSessionDetail>;
}

/**
 * GET /api/magic/rituals/sessions/?scene=<sceneId>
 *
 * Sessions whose captured origin scene (`RitualSession.scene`, #2159 Task 5)
 * is `sceneId` — server-scoped to the requesting user's own sessions
 * (initiator or invited participant; see `RitualSessionViewSet.get_queryset`).
 * `RitualSession` persists only during PENDING/READY (deleted outright on
 * fire/cancel/expiry/threshold-killing decline — see the model docstring), so
 * a non-empty result already IS the PENDING/READY signal; no separate status
 * field exists to check. Backs `RitualProposedChip` (#2159 Task 7).
 *
 * The `?scene=` filter param exists on `RitualSessionFilterSet` but is absent
 * from the generated OpenAPI schema — drf-spectacular cannot introspect this
 * viewset's request-dependent filterset (a pre-existing gap; the
 * as_invitee/as_initiator/ritual/participation_rule params are equally
 * undocumented there). Built as a raw query string rather than a typed
 * request param for that reason.
 */
export async function fetchRitualSessionsForScene(sceneId: number): Promise<RitualSessionList[]> {
  const res = await apiFetch(`${SESSIONS_URL}/?scene=${sceneId}`);
  if (!res.ok) throw new Error('Failed to load ritual sessions for scene');
  return res.json() as Promise<RitualSessionList[]>;
}

/** The pending sessions one of the requester's characters leads or is invited to. */
export async function fetchRitualSessionsForCharacter(
  characterId: number
): Promise<RitualSessionList[]> {
  const res = await apiFetch(`${SESSIONS_URL}/?character=${characterId}`);
  if (!res.ok) throw new Error('Failed to load ritual sessions for character');
  return res.json() as Promise<RitualSessionList[]>;
}

// ---------------------------------------------------------------------------
// RitualSession writes (Covenants Slice B)
// ---------------------------------------------------------------------------

/**
 * POST /api/magic/rituals/sessions/
 * Draft a new ritual session as initiator.
 */
export async function draftRitualSession(
  body: RitualSessionDraftRequest
): Promise<RitualSessionDraft> {
  const res = await apiFetch(`${SESSIONS_URL}/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to start the ritual session');
  return res.json() as Promise<RitualSessionDraft>;
}

/**
 * POST /api/magic/rituals/sessions/{id}/accept/
 * Accept an invitation, supplying optional participant_kwargs and references.
 */
export async function acceptRitualSession(
  id: number,
  body: RitualSessionAcceptRequest
): Promise<RitualSessionAccept> {
  const res = await apiFetch(`${SESSIONS_URL}/${id}/accept/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to accept ritual session');
  return res.json() as Promise<RitualSessionAccept>;
}

/**
 * POST /api/magic/rituals/sessions/{id}/decline/
 * Decline an invitation. Returns 204 if the session was deleted entirely.
 */
export async function declineRitualSession(id: number): Promise<RitualSessionAccept | null> {
  const res = await apiFetch(`${SESSIONS_URL}/${id}/decline/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to decline ritual session');
  // 204 → session was deleted; no body
  if (res.status === 204) return null;
  return res.json() as Promise<RitualSessionAccept>;
}

/**
 * POST /api/magic/rituals/sessions/{id}/fire/
 * Initiator fires the session once threshold is met.
 * Returns the updated RitualSessionList row (the session is closed after fire).
 */
export async function fireRitualSession(id: number): Promise<RitualSessionList> {
  const res = await apiFetch(`${SESSIONS_URL}/${id}/fire/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to perform the ritual');
  return res.json() as Promise<RitualSessionList>;
}

/**
 * DELETE /api/magic/rituals/sessions/{id}/
 * Cancel a session (initiator-only). Returns 204.
 */
export async function cancelRitualSession(id: number): Promise<void> {
  const res = await apiFetch(`${SESSIONS_URL}/${id}/`, {
    method: 'DELETE',
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to cancel ritual session');
}
