/**
 * Magic API functions
 *
 * Covers Soul Tether endpoints, Thread reads, CharacterResonance reads,
 * Thread Hub Summary, Thread mutations (weave/patch/retire/imbue/cross-xp-lock),
 * pull preview/commit, and teaching offers.
 *
 * Uses apiFetch from @/evennia_replacements/api.
 *
 * Note: Soul Tether *formation* (acceptance) goes through
 * POST /api/magic/rituals/perform/ via usePerformRitual in the rituals module.
 */

import { aboutSheet } from '@/evennia_replacements/aboutSheet';
import { apiFetch } from '@/evennia_replacements/api';
import { readErrorDetail } from '@/lib/errors';
import { fetchAllPages } from '@/lib/pagination';
import { dispatchCanvasAction, type DispatchResult } from '@/map-canvas/dispatch';
import { getRituals } from '@/rituals/api';
import type { components } from '@/generated/api';
import type { SineatingOption } from '@/magic/sineating';
import type {
  CatalogResonance,
  RecordedAct,
  KindledReading,
  MoodChoice,
  ManifestChoice,
  ReflectionOption,
  ThreadResonanceOptions,
  AcceptTeachingOfferResponse,
  AlterationLibraryEntry,
  AlterationResolvePayload,
  AlterationResolveResponse,
  ApplicablePullsRequest,
  AudereOfferResult,
  AudereRespondRequest,
  AudereMajoraCrossingResult,
  AudereMajoraRespondRequest,
  AudereUltimateState,
  BindMotifStyleRequest,
  BuyThreadPerkRequest,
  ChooseUltimateRequest,
  CharacterGift,
  CharacterResonance,
  CrossXPLockRequest,
  CrossXPLockResponse,
  DissolveRequest,
  EntryFlourishRespondRequest,
  EntryFlourishResult,
  GlimpseDistinctionLinkRequest,
  HeldThreadPerks,
  ImbueRequest,
  ImbueResponse,
  MotifFacetRequest,
  MotifStyleBindingsResponse,
  PaginatedDriftConversionOfferList,
  SettlingRitePerformRequest,
  SettlingRiteReading,
  SettlingRiteResult,
  MageScar,
  MageScarLookPayload,
  PaginatedPendingAlterationList,
  PaginatedPendingAudereOfferList,
  PaginatedPendingAudereMajoraOfferList,
  PaginatedPendingEntryFlourishOfferList,
  PaginatedPendingStageAdvanceOfferList,
  PaginatedStyleList,
  PaginatedTeachingOfferList,
  PaginatedThreadList,
  PathIntentResponse,
  PathOptions,
  PatchThreadRequest,
  PendingStageAdvanceOffer,
  PerkPreview,
  PreviewThreadPerkRequest,
  PullPreviewRequest,
  PullPreviewResponse,
  ReadiedUltimate,
  RenameThreadPerkRequest,
  RescueOutcome,
  RescueRequest,
  SineatingDeclineRequest,
  SetGlimpseProseRequest,
  SetGlimpseTagsRequest,
  ShowThreadPerkRequest,
  SoulTetherDetail,
  StageAdvanceBonusResult,
  StageAdvanceRespondRequest,
  TechniqueCostBreakdown,
  TechniqueDesignRequest,
  ThreadPerkList,
  ThreadPerkResult,
  TechniqueProgressMeter,
  TetherBond,
  Thread,
  ThreadDetail,
  ThreadApplicability,
  ThreadHubSummary,
  TrainTechniqueRequest,
  TrainTechniqueResult,
  UnbindMotifStyleRequest,
  WeaveThreadRequest,
} from './types';

export type Technique = components['schemas']['Technique'];

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function jsonHeaders(): HeadersInit {
  return { 'Content-Type': 'application/json' };
}

// ---------------------------------------------------------------------------
// URL constants
// ---------------------------------------------------------------------------

const SOUL_TETHER_URL = '/api/magic/soul-tether';
const THREADS_URL = '/api/magic/threads';
const CHAR_RESONANCES_URL = '/api/magic/character-resonances';
const CHARACTER_GIFTS_URL = '/api/magic/character-gifts';
const RELATIONSHIPS_URL = '/api/relationships/relationships';
const THREAD_HUB_SUMMARY_URL = '/api/magic/thread-hub-summary/';
const THREAD_PULL_PREVIEW_URL = '/api/magic/thread-pull-preview/';
const TEACHING_OFFERS_URL = '/api/magic/teaching-offers';
const TECHNIQUES_URL = '/api/magic/techniques';
const PENDING_ALTERATIONS_URL = '/api/magic/pending-alterations';
const AUDERE_URL = '/api/magic/audere';
const AUDERE_MAJORA_URL = '/api/magic/audere-majora';
const ENTRY_FLOURISH_URL = '/api/magic/entry-flourish';
const DRIFT_CORRECTION_URL = '/api/magic/drift-correction';
const PATH_INTENT_URL = '/api/progression/path-intent/';
const PATH_OPTIONS_URL = '/api/progression/path-options/';
const MOTIF_STYLES_URL = '/api/magic/motif-styles';
const ITEMS_STYLES_URL = '/api/items/styles';
const CHARACTER_AURAS_URL = '/api/magic/character-auras';
const TECHNIQUE_PROGRESS_URL = '/api/magic/technique-progress';
const THREAD_PERKS_URL = '/api/magic/thread-perks';
const MAGE_SCARS_URL = '/api/magic/mage-scars';

// ---------------------------------------------------------------------------
// Soul Tether reads
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/soul-tether/{relationship_id}/
 *
 * Returns tether state: Hollow current/max, Thread levels, Sineater stats.
 * The path param is the CharacterRelationship PK — either directional row works.
 */
export async function getSoulTetherDetail(relationshipId: number): Promise<SoulTetherDetail> {
  const res = await apiFetch(`${SOUL_TETHER_URL}/${relationshipId}/`);
  if (!res.ok) throw new Error(`Failed to load the soul tether`);
  return res.json() as Promise<SoulTetherDetail>;
}

/**
 * GET /api/magic/soul-tether/stage-advance/pending/
 *
 * Sineater-facing inbox: pending stage-advance bonus offers.
 */
export async function getPendingStageAdvanceOffers(): Promise<PaginatedPendingStageAdvanceOfferList> {
  const res = await apiFetch(`${SOUL_TETHER_URL}/stage-advance/pending/`);
  if (!res.ok) throw new Error('Failed to load corruption offers');
  return res.json() as Promise<PaginatedPendingStageAdvanceOfferList>;
}

// ---------------------------------------------------------------------------
// Soul Tether mutations
// ---------------------------------------------------------------------------

/**
 * POST /api/magic/soul-tether/dissolve/
 *
 * Either party may dissolve the bond. Returns 200 with no body on success.
 */
export async function dissolveSoulTether(body: DissolveRequest): Promise<void> {
  const res = await apiFetch(`${SOUL_TETHER_URL}/dissolve/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to dissolve Soul Tether');
  }
}

/**
 * POST /api/magic/soul-tether/rescue/
 *
 * Sineater performs the rescue ritual on the Sinner (stage 3+ only).
 * Returns RescueOutcome with severity_reduced, stage changes, and strain taken.
 */
export async function performRescue(body: RescueRequest): Promise<RescueOutcome> {
  const res = await apiFetch(`${SOUL_TETHER_URL}/rescue/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to perform Soul Tether rescue');
  }

  return res.json() as Promise<RescueOutcome>;
}

/**
 * POST /api/magic/soul-tether/stage-advance/respond/
 *
 * Sineater responds to a stage-advance bonus offer (units_committed=0 = decline).
 * Returns StageAdvanceBonusResult with the outcome.
 */
export async function respondToStageAdvance(
  body: StageAdvanceRespondRequest
): Promise<StageAdvanceBonusResult> {
  const res = await apiFetch(`${SOUL_TETHER_URL}/stage-advance/respond/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to answer the corruption offer');
  }

  return res.json() as Promise<StageAdvanceBonusResult>;
}

// ---------------------------------------------------------------------------
// Thread reads
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/threads/
 *
 * Returns threads the requesting account owns (staff can see all), excluding
 * soft-retired rows.
 */
export async function getThreads(characterSheetId?: number): Promise<PaginatedThreadList> {
  // `owner` is the ThreadFilter's CharacterSheet narrowing (#3898); omitted, the list
  // stays account-scoped as every earlier caller expects.
  const query = characterSheetId != null ? `?owner=${characterSheetId}` : '';
  const res = await apiFetch(`${THREADS_URL}/${query}`);
  if (!res.ok) throw new Error('Failed to load threads');
  return res.json() as Promise<PaginatedThreadList>;
}

// ---------------------------------------------------------------------------
// CharacterResonance reads
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/character-resonances/
 *
 * Returns CharacterResonance rows scoped to the requesting account. When
 * ``characterSheetId`` is provided, narrows the response to that one
 * character — required for callers operating on a single character so
 * users with alts don't see a mixed list. Used by ResonancePickerField,
 * the thread hub/detail pages, and the soul-tether dialogs.
 */
export async function getCharacterResonances(
  characterSheetId?: number
): Promise<CharacterResonance[]> {
  const url =
    characterSheetId != null
      ? `${CHAR_RESONANCES_URL}/?character_sheet=${characterSheetId}`
      : `${CHAR_RESONANCES_URL}/`;
  const res = await apiFetch(url);
  if (!res.ok) throw new Error('Failed to load character resonances');
  return res.json() as Promise<CharacterResonance[]>;
}

/**
 * GET /api/magic/character-gifts/?character=<id>
 *
 * The gifts a character holds (`CharacterGiftViewSet`, `pagination_class = None`
 * — bare array). Each row's `gift_detail` is the Gift catalog entry (id, name) —
 * `promote_summon`'s `gift_id` kwarg wants `gift_detail.id`, not this row's own
 * `id`. Backs the Bind-as-companion gift picker (#4091).
 */
export async function fetchCharacterGifts(characterId: number): Promise<CharacterGift[]> {
  const res = await apiFetch(`${CHARACTER_GIFTS_URL}/?character=${characterId}`);
  if (!res.ok) throw new Error('Failed to load character gifts');
  return res.json() as Promise<CharacterGift[]>;
}

// ---------------------------------------------------------------------------
// Pending offer detail reads (used for refresh after mutation)
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/soul-tether/stage-advance/pending/{id}/
 */
export async function getPendingStageAdvanceOffer(id: number): Promise<PendingStageAdvanceOffer> {
  const res = await apiFetch(`${SOUL_TETHER_URL}/stage-advance/pending/${id}/`);
  if (!res.ok) throw new Error(`Failed to load the corruption offer`);
  return res.json() as Promise<PendingStageAdvanceOffer>;
}

// ---------------------------------------------------------------------------
// Tether bond enumeration
// ---------------------------------------------------------------------------

/**
 * Fetch the tethers myCharacterSheetId holds.
 *
 * A tether is written on both characters' sides, and the relationships endpoint
 * lists only the caller's own sides, so asking by source finds every one. It
 * answers nothing for a character the caller does not play.
 */
export async function getMyTetherBonds(myCharacterSheetId: number): Promise<TetherBond[]> {
  const res = await apiFetch(
    `${RELATIONSHIPS_URL}/?is_soul_tether=true&page_size=100&source=${myCharacterSheetId}`
  );
  if (!res.ok) throw new Error('Failed to load tether bonds (source query)');

  const data = (await res.json()) as { results: { id: number; target_name: string }[] };

  return data.results.map((row) => ({
    relationship_id: row.id,
    bonded_character_name: row.target_name,
  }));
}

// ---------------------------------------------------------------------------
// Thread Hub Summary
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/thread-hub-summary/?character_sheet=<id>
 *
 * Returns balances, ready/near-lock/blocked thread ids, and weaving eligibility
 * for the character named (a thread's owner on its page, else the tab's character).
 */
export async function getThreadHubSummary(characterSheetId: number): Promise<ThreadHubSummary> {
  const res = await apiFetch(aboutSheet(THREAD_HUB_SUMMARY_URL, characterSheetId));
  if (!res.ok) throw new Error('Failed to load thread hub summary');
  return res.json() as Promise<ThreadHubSummary>;
}

// ---------------------------------------------------------------------------
// Thread CRUD + actions
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/threads/{id}/
 *
 * Returns the Thread with the given PK.
 */
export async function getThread(id: number): Promise<ThreadDetail> {
  const res = await apiFetch(`${THREADS_URL}/${id}/`);
  if (!res.ok) throw new Error(`Failed to load the thread`);
  return res.json() as Promise<ThreadDetail>;
}

/**
 * GET /api/magic/threads/{id}/resonance-options/
 *
 * The resonances a thread can be retuned to, with projected points and the
 * carried items that pay the rite. Owner-only.
 */
export async function getThreadResonanceOptions(
  id: number,
  move?: { fromResonance?: number | null; amount?: number | null }
): Promise<ThreadResonanceOptions> {
  const query = new URLSearchParams();
  if (move?.fromResonance != null) query.set('from_resonance', String(move.fromResonance));
  if (move?.amount != null) query.set('amount', String(move.amount));
  const queryString = query.toString();
  const suffix = queryString ? `?${queryString}` : '';
  const res = await apiFetch(`${THREADS_URL}/${id}/resonance-options/${suffix}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load resonance options');
  return res.json() as Promise<ThreadResonanceOptions>;
}

/**
 * POST /api/magic/threads/
 *
 * Weaves a new Thread for the character this tab plays, for the given resonance/target.
 */
export async function weaveThread(body: WeaveThreadRequest): Promise<Thread> {
  const res = await apiFetch(`${THREADS_URL}/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to weave thread');
  }
  return res.json() as Promise<Thread>;
}

/**
 * PATCH /api/magic/threads/{id}/
 *
 * Partially updates the thread's narrative fields (name, description).
 */
export async function patchThreadNarrative(id: number, body: PatchThreadRequest): Promise<Thread> {
  const res = await apiFetch(`${THREADS_URL}/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, `Failed to update the thread`);
  }
  return res.json() as Promise<Thread>;
}

/**
 * DELETE /api/magic/threads/{id}/
 *
 * Soft-retires the thread. Returns no body on success (204).
 */
export async function retireThread(id: number): Promise<void> {
  const res = await apiFetch(`${THREADS_URL}/${id}/`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    await readErrorDetail(res, `Failed to retire the thread`);
  }
}

/**
 * POST /api/magic/threads/{id}/cross_xp_lock/
 *
 * Spends XP to cross an XP-lock boundary on the thread.
 * Returns {thread_id, unlocked_level, xp_spent} on success.
 */
export async function crossXPLock(
  threadId: number,
  body: CrossXPLockRequest
): Promise<CrossXPLockResponse> {
  const res = await apiFetch(`${THREADS_URL}/${threadId}/cross_xp_lock/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, `Failed to cross the XP lock`);
  }
  return res.json() as Promise<CrossXPLockResponse>;
}

/** Move a facet thread to another facet for its ``move_cost`` (#6164). */
export async function moveThread(threadId: number, facetId: number): Promise<Thread> {
  const res = await apiFetch(`${THREADS_URL}/${threadId}/move/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({ facet: facetId }),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to move the thread');
  }
  return res.json() as Promise<Thread>;
}

// ---------------------------------------------------------------------------
// Imbue Thread
//
// The canonical Rite of Imbuing is CEREMONY-kind; the web is its specialized
// host UI (Ritual.client_hosted) — POST /api/magic/rituals/perform/ with
// kwargs { thread_id, amount } performs the ceremony AND applies the imbue in
// one call (the backend fuses the finisher). getImbuingRitualId() resolves the
// ritual via the serialized is_imbuing flag.
// ---------------------------------------------------------------------------

/**
 * @internal
 * Module-level cache for the imbuing ritual id.
 * Reset in tests via __resetImbuingRitualIdCacheForTests().
 */
let _imbuingRitualIdCache: number | null = null;

/**
 * Exported ONLY for use in beforeEach in test files. Do not call in production code.
 */
export function __resetImbuingRitualIdCacheForTests(): void {
  _imbuingRitualIdCache = null;
}

/**
 * Resolves the Rite of Imbuing's PK via the serialized is_imbuing flag.
 * Result is cached in module scope.
 */
async function getImbuingRitualId(): Promise<number> {
  if (_imbuingRitualIdCache !== null) return _imbuingRitualIdCache;

  const paginatedList = await getRituals();
  const rituals = paginatedList.results ?? [];

  // Serialized is_imbuing flag (2026-07 audit): the old filter matched
  // service_function_path — a field the serializer never sends — so this
  // find() always failed and web imbuing was unreachable on every server.
  const imbuing = rituals.find((r) => r.is_imbuing);

  if (!imbuing) {
    throw new Error('Imbuing is not available on this server.');
  }

  _imbuingRitualIdCache = imbuing.id;
  return imbuing.id;
}

/**
 * Imbue a thread by spending resonance via the imbuing service ritual.
 *
 * Internally resolves the imbuing ritual id (cached after first call) and
 * dispatches POST /api/magic/rituals/perform/ with kwargs { thread_id, amount }.
 */
export async function imbueThread(body: ImbueRequest): Promise<ImbueResponse> {
  const { performRitual } = await import('@/rituals/api');
  const res = await performRitual({
    ritual_id: body.ritual_id,
    character_sheet_id: body.character_sheet_id,
    kwargs: body.kwargs,
  });
  // performRitual already throws on error; map to our response shape.
  // The backend wraps the ThreadImbueResult dataclass in `result`.
  const raw = res as unknown as {
    message?: string;
    new_perks_open?: boolean;
    result?: {
      resonance_spent?: number;
      developed_points_added?: number;
      bonus_developed_points?: number;
      bonus_percent?: number;
      levels_gained?: number;
      new_level?: number;
      new_developed_points?: number;
      blocked_by?: string;
    };
  };
  return {
    success: true,
    message: raw.message,
    resonance_spent: raw.result?.resonance_spent,
    developed_points_added: raw.result?.developed_points_added,
    bonus_developed_points: raw.result?.bonus_developed_points,
    bonus_percent: raw.result?.bonus_percent,
    levels_gained: raw.result?.levels_gained,
    new_level: raw.result?.new_level,
    new_developed_points: raw.result?.new_developed_points,
    blocked_by: raw.result?.blocked_by,
    new_perks_open: raw.new_perks_open ?? false,
  };
}

/**
 * Resolve the imbuing ritual id and perform imbuing in one call.
 * This is the preferred API for UI usage.
 */
export async function imbueThreadAuto(
  characterSheetId: number,
  threadId: number,
  amount: number,
  resonanceId?: number | null
): Promise<ImbueResponse> {
  const ritualId = await getImbuingRitualId();
  return imbueThread({
    ritual_id: ritualId,
    character_sheet_id: characterSheetId,
    kwargs: {
      thread_id: threadId,
      amount,
      ...(resonanceId != null ? { resonance_id: resonanceId } : {}),
    },
  });
}

// ---------------------------------------------------------------------------
// Pull Preview
// ---------------------------------------------------------------------------

/**
 * POST /api/magic/thread-pull-preview/?character_sheet=<id>
 *
 * Returns a dry-run of pull effects without committing resonance.
 * Use this for user-facing previews; debounce at the call site.
 */
export async function previewPull(body: PullPreviewRequest): Promise<PullPreviewResponse> {
  // The character the pull is for is named in the query, not the body.
  const { character_sheet_id: characterSheetId, ...rest } = body;
  const res = await apiFetch(aboutSheet(THREAD_PULL_PREVIEW_URL, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(rest),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to preview pull effects');
  }
  return res.json() as Promise<PullPreviewResponse>;
}

// ---------------------------------------------------------------------------
// Teaching Offers
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/teaching-offers/
 *
 * Returns paginated ThreadWeavingTeachingOffer records visible to the caller.
 */
export async function getTeachingOffers(): Promise<PaginatedTeachingOfferList> {
  const res = await apiFetch(`${TEACHING_OFFERS_URL}/`);
  if (!res.ok) throw new Error('Failed to load teaching offers');
  return res.json() as Promise<PaginatedTeachingOfferList>;
}

/**
 * POST /api/magic/teaching-offers/{id}/accept/
 *
 * Accepts a ThreadWeavingTeachingOffer as the character this tab plays.
 * Returns {id, unlock_id, xp_spent} for the new CharacterThreadWeavingUnlock.
 */
export async function acceptTeachingOffer(offerId: number): Promise<AcceptTeachingOfferResponse> {
  const res = await apiFetch(`${TEACHING_OFFERS_URL}/${offerId}/accept/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) {
    await readErrorDetail(res, `Failed to accept the teaching offer`);
  }
  return res.json() as Promise<AcceptTeachingOfferResponse>;
}

// ---------------------------------------------------------------------------
// Pending alterations (Mage Scars), #877
// ---------------------------------------------------------------------------

/** DRF validation failure from the resolve endpoint, keyed by field. */
export class AlterationResolveError extends Error {
  constructor(
    message: string,
    public readonly fieldErrors: Record<string, string[]>
  ) {
    super(message);
    this.name = 'AlterationResolveError';
  }
}

/**
 * GET /api/magic/pending-alterations/
 * Account-wide list; server defaults to status=OPEN rows only.
 */
export async function getPendingAlterations(): Promise<PaginatedPendingAlterationList> {
  const res = await apiFetch(`${PENDING_ALTERATIONS_URL}/`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load pending alterations');
  return res.json() as Promise<PaginatedPendingAlterationList>;
}

/**
 * GET /api/magic/pending-alterations/{id}/library/
 * Tier-matched library entries, matching-affinity entries first (server-ordered).
 */
export async function getAlterationLibrary(pendingId: number): Promise<AlterationLibraryEntry[]> {
  const res = await apiFetch(`${PENDING_ALTERATIONS_URL}/${pendingId}/library/`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load the alteration library');
  return res.json() as Promise<AlterationLibraryEntry[]>;
}

/**
 * POST /api/magic/pending-alterations/{id}/resolve/
 * Library path: { library_template_id }. Scratch path: full authoring payload.
 * 400 → AlterationResolveError carrying DRF field errors (the validator raises
 * everything as non_field_errors; only DRF field checks key by field).
 */
export async function resolveAlteration(
  pendingId: number,
  payload: AlterationResolvePayload
): Promise<AlterationResolveResponse> {
  const res = await apiFetch(`${PENDING_ALTERATIONS_URL}/${pendingId}/resolve/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    let fieldErrors: Record<string, string[]> = {};
    let message = 'Failed to resolve the alteration';
    try {
      const body = (await res.json()) as Record<string, unknown>;
      if (typeof body.detail === 'string') {
        message = body.detail;
      } else {
        fieldErrors = Object.fromEntries(
          Object.entries(body)
            .filter(([k]) => k !== 'detail')
            .map(([k, v]) => [k, Array.isArray(v) ? v.map(String) : [String(v)]])
        );
        message = fieldErrors.non_field_errors?.[0] ?? message;
      }
    } catch {
      // body wasn't JSON; keep generic message
    }
    throw new AlterationResolveError(message, fieldErrors);
  }
  return res.json() as Promise<AlterationResolveResponse>;
}

// ---------------------------------------------------------------------------
// Audere offers, #873
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/audere/pending/
 *
 * Account-scoped inbox: pending Audere offers for the caller's characters.
 */
export async function getPendingAudereOffers(): Promise<PaginatedPendingAudereOfferList> {
  const res = await apiFetch(`${AUDERE_URL}/pending/`);
  if (!res.ok) throw new Error('Failed to load pending Audere offers');
  return res.json() as Promise<PaginatedPendingAudereOfferList>;
}

/**
 * POST /api/magic/audere/respond/
 *
 * Accept or decline a pending Audere offer (accept=false declines).
 * Returns AudereOfferResult with the outcome.
 */
export async function respondToAudere(body: AudereRespondRequest): Promise<AudereOfferResult> {
  const res = await apiFetch(`${AUDERE_URL}/respond/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to respond to Audere offer');
  }

  return res.json() as Promise<AudereOfferResult>;
}

/**
 * GET /api/magic/audere/ultimates/ (#4098), for the character this tab plays
 *
 * The in-progress reveal (known/undiscovered cards grouped by source), the
 * already-readied ultimate for this Audere, and the deferred-death banner
 * text — cheap to call even when no ceremony is active (reveal/readied come
 * back null, deferred_death_text empty).
 */
export async function getAudereUltimates(): Promise<AudereUltimateState> {
  const res = await apiFetch(`${AUDERE_URL}/ultimates/`);
  if (!res.ok) throw new Error('Failed to load Audere ultimates');
  return res.json() as Promise<AudereUltimateState>;
}

/**
 * POST /api/magic/audere/ultimates/choose/ (#4098)
 *
 * Reveals (or re-casts a known) ultimate by its choice_key and readies it as
 * this Audere's cast. 400 on a bad/stale key carries a `user_message`.
 */
export async function chooseUltimate(body: ChooseUltimateRequest): Promise<ReadiedUltimate> {
  const res = await apiFetch(`${AUDERE_URL}/ultimates/choose/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to choose an ultimate');
  }

  return res.json() as Promise<ReadiedUltimate>;
}

// ---------------------------------------------------------------------------
// Audere Majora (Crossing offer), #543
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/audere-majora/pending/
 *
 * Account-scoped inbox: pending Audere Majora crossing offers for the caller's characters.
 */
export async function getPendingAudereMajoraOffers(): Promise<PaginatedPendingAudereMajoraOfferList> {
  const res = await apiFetch(`${AUDERE_MAJORA_URL}/pending/`);
  if (!res.ok) throw new Error('Failed to load pending Audere Majora offers');
  return res.json() as Promise<PaginatedPendingAudereMajoraOfferList>;
}

/**
 * POST /api/magic/audere-majora/respond/
 *
 * Accept (with path + declaration) or decline a pending Audere Majora crossing offer.
 */
export async function respondToAudereMajora(
  body: AudereMajoraRespondRequest
): Promise<AudereMajoraCrossingResult> {
  const res = await apiFetch(`${AUDERE_MAJORA_URL}/respond/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to respond to Audere Majora crossing offer');
  }

  return res.json() as Promise<AudereMajoraCrossingResult>;
}

// ---------------------------------------------------------------------------
// Entry-flourish offers, #1140
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/entry-flourish/pending/
 *
 * Account-scoped inbox: pending entry-flourish offers for the caller's characters.
 */
export async function getPendingEntryFlourishOffers(): Promise<PaginatedPendingEntryFlourishOfferList> {
  const res = await apiFetch(`${ENTRY_FLOURISH_URL}/pending/`);
  if (!res.ok) throw new Error('Failed to load pending entry-flourish offers');
  return res.json() as Promise<PaginatedPendingEntryFlourishOfferList>;
}

/**
 * POST /api/magic/entry-flourish/respond/
 *
 * Pick a resonance to broadcast for a pending entry-flourish offer.
 * Returns EntryFlourishResult with the resonance granted and amount.
 */
export async function respondToEntryFlourish(
  body: EntryFlourishRespondRequest
): Promise<EntryFlourishResult> {
  const res = await apiFetch(`${ENTRY_FLOURISH_URL}/respond/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to respond to entry-flourish offer');
  }

  return res.json() as Promise<EntryFlourishResult>;
}

// ---------------------------------------------------------------------------
// Drift conversion offers, #4733
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/drift-correction/pending/
 *
 * Account-scoped inbox: the caller's characters' open chances to atone (one each, #5124).
 */
export async function getPendingDriftConversionOffers(): Promise<PaginatedDriftConversionOfferList> {
  const res = await apiFetch(`${DRIFT_CORRECTION_URL}/pending/`);
  if (!res.ok) throw new Error('Failed to load your chances to atone');
  return res.json() as Promise<PaginatedDriftConversionOfferList>;
}

const SETTLING_RITE_URL = '/api/magic/settling-rite/';

/**
 * GET /api/magic/settling-rite/?character_sheet=<id>
 *
 * What the rite of settling would take (the character's waiting reflections), the carried
 * items that count as its offering, and whether it is set up. Owner only.
 */
export async function getSettlingRite(characterSheetId: number): Promise<SettlingRiteReading> {
  const res = await apiFetch(`${SETTLING_RITE_URL}?character_sheet=${characterSheetId}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load your reflections');
  return res.json() as Promise<SettlingRiteReading>;
}

/**
 * POST /api/magic/settling-rite/?character_sheet=<id>
 *
 * Perform the rite of settling: one offering, one roll, every waiting reflection. A refusal
 * is a 400 `{detail}`, surfaced as the thrown error's message.
 */
export async function performSettlingRite(
  body: SettlingRitePerformRequest
): Promise<SettlingRiteResult> {
  // The character is named in the query, as on the read, not in the body.
  const { character_sheet_id: characterSheetId, ...rest } = body;
  const res = await apiFetch(aboutSheet(SETTLING_RITE_URL, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(rest),
  });

  if (!res.ok) {
    await readErrorDetail(res, 'Failed to perform the rite');
  }

  return res.json() as Promise<SettlingRiteResult>;
}

// ---------------------------------------------------------------------------
// PathIntent, #543
// ---------------------------------------------------------------------------

/**
 * GET /api/progression/path-intent/?character_sheet=<id>
 *
 * Returns the character's current path intent (or null if not set).
 */
export async function getPathIntent(characterId: number): Promise<PathIntentResponse> {
  const res = await apiFetch(aboutSheet(PATH_INTENT_URL, characterId));
  if (!res.ok) throw new Error('Failed to load path intent');
  return res.json() as Promise<PathIntentResponse>;
}

/**
 * PUT /api/progression/path-intent/?character_sheet=<id>
 *
 * Declare or overwrite the character's path intent.
 */
export async function putPathIntent(
  characterId: number,
  pathId: number
): Promise<PathIntentResponse> {
  const res = await apiFetch(aboutSheet(PATH_INTENT_URL, characterId), {
    method: 'PUT',
    headers: jsonHeaders(),
    body: JSON.stringify({ path_id: pathId }),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to declare path intent');
  }
  return res.json() as Promise<PathIntentResponse>;
}

/**
 * DELETE /api/progression/path-intent/?character_sheet=<id>
 *
 * Clear the character's path intent. Returns 204 with no body.
 */
export async function deletePathIntent(characterId: number): Promise<void> {
  const res = await apiFetch(aboutSheet(PATH_INTENT_URL, characterId), {
    method: 'DELETE',
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to clear path intent');
  }
}

/**
 * GET /api/progression/path-options/
 * Current path + selectable next-stage paths for the character this tab plays.
 */
export async function getNextPathOptions(): Promise<PathOptions> {
  const res = await apiFetch(PATH_OPTIONS_URL);
  if (!res.ok) throw new Error('Failed to load path options');
  return res.json() as Promise<PathOptions>;
}

// ---------------------------------------------------------------------------
// Technique detail
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/techniques/{id}/
 *
 * Returns a single Technique with intensity, control, anima_cost and other stats.
 * The technique's authored stats; the cast card shows runtime ones from `cast_preview` (#4799).
 */
export async function getTechnique(id: number): Promise<Technique> {
  const res = await apiFetch(`${TECHNIQUES_URL}/${id}/`);
  if (!res.ok) throw new Error(`Failed to load the technique`);
  return res.json() as Promise<Technique>;
}

// ---------------------------------------------------------------------------
// Technique price + author
// ---------------------------------------------------------------------------

/**
 * The character a design is for goes in the query (the builder page lets a player pick which
 * of their characters authors). Staff author with no character and name none.
 */
function designUrl(url: string, characterId: number | undefined): string {
  return characterId === undefined ? url : aboutSheet(url, characterId);
}

/**
 * POST /api/magic/techniques/price/
 *
 * Dry-run: prices a technique design and returns the cost breakdown.
 * No rows are created. Use for live budget meter; debounce at call site.
 */
export async function priceTechnique(
  body: TechniqueDesignRequest
): Promise<TechniqueCostBreakdown> {
  const { character_id: characterId, ...design } = body;
  const res = await apiFetch(designUrl(`${TECHNIQUES_URL}/price/`, characterId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(design),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to price technique');
  }
  return res.json() as Promise<TechniqueCostBreakdown>;
}

/**
 * POST /api/magic/techniques/author/
 *
 * Author a technique via the budget policy layer.
 * Player path: enforces budget, binds CharacterTechnique.
 * Staff path: advisory budget, no character binding.
 *
 * Returns the created Technique; on a 400 the error body may include a
 * `breakdown` field alongside `detail` — `readErrorDetail` surfaces the
 * `detail` message so callers receive a human-readable error.
 */
export async function authorTechnique(
  body: TechniqueDesignRequest
): Promise<Technique & { breakdown: TechniqueCostBreakdown }> {
  const { character_id: characterId, ...design } = body;
  const res = await apiFetch(designUrl(`${TECHNIQUES_URL}/author/`, characterId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(design),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to create the technique');
  }
  return res.json() as Promise<Technique & { breakdown: TechniqueCostBreakdown }>;
}

// ---------------------------------------------------------------------------
// Applicable Pulls
// ---------------------------------------------------------------------------

const APPLICABLE_PULLS_URL = '/api/magic/applicable-pulls/';

/**
 * POST /api/magic/applicable-pulls/
 *
 * Returns per-thread applicability rows for the given action context.
 * Each row: { thread_id, applicable, inapplicable_reason }.
 * Designed to be called from useApplicablePulls; do not call directly in components.
 */
export async function fetchApplicablePulls(
  body: ApplicablePullsRequest
): Promise<ThreadApplicability[]> {
  const res = await apiFetch(APPLICABLE_PULLS_URL, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to fetch applicable pulls');
  }
  return res.json() as Promise<ThreadApplicability[]>;
}

// ---------------------------------------------------------------------------
// Character Anima
// ---------------------------------------------------------------------------

const CHARACTER_ANIMA_URL = '/api/magic/character-anima/';

/** Shape of CharacterAnima records returned by GET /api/magic/character-anima/. */
export interface CharacterAnimaRecord {
  id: number;
  character: number;
  current: number;
  maximum: number;
  /** Qualitative anima word for status surfaces (#1446), e.g. "steady". */
  band: string;
  last_recovery: string | null;
}

/**
 * GET /api/magic/character-anima/?character=<characterId>
 *
 * Returns CharacterAnima records visible to the authenticated user,
 * narrowed to the given character (ObjectDB PK).
 *
 * The response is a paginated list; we return the first result's record
 * since each character has at most one CharacterAnima row.
 */
export async function getCharacterAnima(characterId: number): Promise<CharacterAnimaRecord | null> {
  const res = await apiFetch(`${CHARACTER_ANIMA_URL}?character=${characterId}`);
  if (!res.ok) throw new Error(`Failed to load anima`);
  const data = (await res.json()) as { results?: CharacterAnimaRecord[] } | CharacterAnimaRecord[];
  // Handle both paginated (results array) and bare array responses.
  const list: CharacterAnimaRecord[] = Array.isArray(data)
    ? data
    : ((data as { results?: CharacterAnimaRecord[] }).results ?? []);
  return list[0] ?? null;
}

// ---------------------------------------------------------------------------
// Motif style bindings, #2030
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/motif-styles/?character_sheet=<id>
 *
 * The current Motif style bindings for the character named in the query (the sheet page
 * can show another of the player's characters). Wire contract: ListMotifStylesAction —
 * src/actions/definitions/motif_style.py.
 */
export async function getMotifStyleBindings(
  characterId: number
): Promise<MotifStyleBindingsResponse> {
  const res = await apiFetch(aboutSheet(`${MOTIF_STYLES_URL}/`, characterId));
  if (!res.ok) throw new Error('Failed to load style bindings');
  return res.json() as Promise<MotifStyleBindingsResponse>;
}

/**
 * POST /api/magic/motif-styles/bind/
 *
 * Bind a Style to one of the claimed resonances of the character named by
 * `?character_sheet=`. 400s (audacity cap exceeded, unclaimed
 * resonance, unknown style) carry a `{detail}` string — surfaced via
 * readErrorDetail for the caller to render.
 */
export async function bindMotifStyle(
  characterId: number,
  body: BindMotifStyleRequest
): Promise<unknown> {
  const res = await apiFetch(aboutSheet(`${MOTIF_STYLES_URL}/bind/`, characterId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to bind style');
  }
  return res.json();
}

/**
 * POST /api/magic/motif-styles/bind-facet/ or .../unbind-facet/ (#5021)
 *
 * Tie a facet to (or untie it from) one of the claimed resonances of the
 * character named by `?character_sheet=`. 400s (cap reached,
 * unclaimed resonance, a signed flourish still needs the facet) carry a
 * `{detail}` string, surfaced via readErrorDetail.
 */
export async function setMotifFacet(
  characterId: number,
  body: MotifFacetRequest,
  tie: boolean
): Promise<unknown> {
  const path = tie ? 'bind-facet' : 'unbind-facet';
  const res = await apiFetch(aboutSheet(`${MOTIF_STYLES_URL}/${path}/`, characterId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, tie ? 'Failed to tie facet' : 'Failed to untie facet');
  }
  return res.json();
}

/**
 * POST /api/magic/motif-styles/unbind/
 *
 * Remove a Style binding for the character named by `?character_sheet=`.
 * 400 (style not bound) carries a `{detail}` string.
 */
export async function unbindMotifStyle(
  characterId: number,
  body: UnbindMotifStyleRequest
): Promise<unknown> {
  const res = await apiFetch(aboutSheet(`${MOTIF_STYLES_URL}/unbind/`, characterId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to unbind style');
  }
  return res.json();
}

/**
 * GET /api/items/styles/
 *
 * Player-facing Style catalog for the Motif style-binding picker. Read-only
 * ViewSet, paginated (page_size=50 — ItemTemplatePagination); the bind form
 * only needs the first page for the current catalog size.
 */
export async function getStyleCatalog(): Promise<PaginatedStyleList> {
  const res = await apiFetch(`${ITEMS_STYLES_URL}/`);
  if (!res.ok) throw new Error('Failed to load style catalog');
  return res.json() as Promise<PaginatedStyleList>;
}

// ---------------------------------------------------------------------------
// Glimpse aura actions, #2427 — the "finish later" character-sheet editor.
//
// Wire contract: CharacterAuraViewSet (src/world/magic/views.py). Every
// action returns CharacterAuraSerializer(aura).data, which does NOT include
// glimpse_tags/glimpse_story/can_finish_glimpse (those live only in the
// character-sheet payload's AuraData) — callers should invalidate the
// character-sheet query rather than read this response.
// ---------------------------------------------------------------------------

/**
 * POST /api/magic/character-auras/{id}/set-glimpse-tags/ — write the answers to one or
 * more parts of the Glimpse, together or not at all (#5292). An answer gives its card,
 * and a player cannot change an answered part.
 */
export async function setGlimpseTags(
  auraId: number,
  body: SetGlimpseTagsRequest
): Promise<unknown> {
  const res = await apiFetch(`${CHARACTER_AURAS_URL}/${auraId}/set-glimpse-tags/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to set glimpse tags');
  }
  return res.json();
}

/** POST /api/magic/character-auras/{id}/set-glimpse-prose/ — write the glimpse story prose. */
export async function setGlimpseProse(
  auraId: number,
  body: SetGlimpseProseRequest
): Promise<unknown> {
  const res = await apiFetch(`${CHARACTER_AURAS_URL}/${auraId}/set-glimpse-prose/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to save the glimpse story');
  }
  return res.json();
}

/**
 * POST /api/magic/character-auras/{id}/link-glimpse-distinction/
 *
 * `body.character_distinction_id` is a CharacterDistinction row pk — see the
 * NOTE on `GlimpseDistinctionLinkRequest` (magic/types.ts) for the CG-vs-live
 * id-space distinction.
 */
export async function linkGlimpseDistinction(
  auraId: number,
  body: GlimpseDistinctionLinkRequest
): Promise<unknown> {
  const res = await apiFetch(`${CHARACTER_AURAS_URL}/${auraId}/link-glimpse-distinction/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to link distinction to the glimpse');
  }
  return res.json();
}

/** POST /api/magic/character-auras/{id}/unlink-glimpse-distinction/ — same body shape as link. */
export async function unlinkGlimpseDistinction(
  auraId: number,
  body: GlimpseDistinctionLinkRequest
): Promise<unknown> {
  const res = await apiFetch(`${CHARACTER_AURAS_URL}/${auraId}/unlink-glimpse-distinction/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to unlink distinction from the glimpse');
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Technique progress meters, #2739
//
// Wire contract: TechniqueProgressViewSet (src/world/magic/views_technique_progress.py),
// character scoping mirrors MotifStyleViewSet — `?character_sheet=` names the character
// the page is about, validated as one the requester may play.
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/technique-progress/
 *
 * The training meters (in-progress technique acquisitions) for the character
 * named by `?character_sheet=`. Bare array — the view's `list` returns
 * `Response(serializer.data)` directly, no pagination class.
 */
export async function getTechniqueProgress(characterId: number): Promise<TechniqueProgressMeter[]> {
  const res = await apiFetch(aboutSheet(`${TECHNIQUE_PROGRESS_URL}/`, characterId));
  if (!res.ok) throw new Error('Failed to load technique training meters');
  return res.json() as Promise<TechniqueProgressMeter[]>;
}

/**
 * POST /api/magic/technique-progress/{technique_id}/train/
 *
 * Runs one training session against an in-progress meter for the character
 * named by `?character_sheet=`. `technique_id` is the `Technique` pk
 * (matching `TrainTechniqueAction`'s own kwarg), not the `TechniqueProgress`
 * row's pk. 400s (no meter, weekly cap hit, can't afford the AP, meter stale)
 * carry a `{detail}` string — surfaced via `readErrorDetail`.
 */
export async function trainTechnique(
  characterId: number,
  techniqueId: number,
  body?: TrainTechniqueRequest
): Promise<TrainTechniqueResult> {
  const res = await apiFetch(
    aboutSheet(`${TECHNIQUE_PROGRESS_URL}/${techniqueId}/train/`, characterId),
    {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(body ?? {}),
    }
  );
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to train that technique');
  }
  return res.json() as Promise<TrainTechniqueResult>;
}

// ---------------------------------------------------------------------------
// Technique picker (#4341)
// ---------------------------------------------------------------------------

const MANIFEST_CHOICES_URL = '/api/magic/manifest-choices/';

/**
 * GET /api/magic/manifest-choices/?character_sheet=<id> (#4341): each manifesting
 * technique the character knows, its options (bond holds or the reason it does not)
 * and the current pick. Owner or staff only.
 */
export async function getManifestChoices(characterSheetId: number): Promise<ManifestChoice[]> {
  const res = await apiFetch(`${MANIFEST_CHOICES_URL}?character_sheet=${characterSheetId}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load what your techniques bring');
  const page = (await res.json()) as { results: ManifestChoice[] };
  return page.results;
}

/** Dispatch `manifest_set` as `characterId`: choose what a technique brings (#4341). */
export function setManifestChoice(
  characterId: number,
  techniqueId: number,
  optionId: number
): Promise<DispatchResult> {
  return dispatchCanvasAction(characterId, 'manifest_set', {
    technique_id: techniqueId,
    option_id: optionId,
  });
}

// ---------------------------------------------------------------------------
// Your resonances (#5124)
// ---------------------------------------------------------------------------

const KINDLED_RESONANCES_URL = '/api/magic/kindled-resonances/';
const RESONANCE_CATALOG_URL = '/api/magic/resonances/';

/** GET /api/magic/resonances/ (#5308): every resonance, unpaginated, whoever holds it. */
export async function getResonanceCatalog(): Promise<CatalogResonance[]> {
  const res = await apiFetch(RESONANCE_CATALOG_URL);
  if (!res.ok) await readErrorDetail(res, 'Failed to load resonances');
  return (await res.json()) as CatalogResonance[];
}

/**
 * GET /api/magic/kindled-resonances/?character_sheet=<id> (#5124): each resonance the
 * character holds, whether a situation kindles it now, the strength word and the reasons, and
 * the impulses the corruption they carry stirs (#5177). Owner or staff only.
 */
export async function getKindledResonances(characterSheetId: number): Promise<KindledReading> {
  const res = await apiFetch(`${KINDLED_RESONANCES_URL}?character_sheet=${characterSheetId}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load your resonances');
  const page = (await res.json()) as KindledReading;
  return { results: page.results, impulses: page.impulses };
}

// ---------------------------------------------------------------------------
// Recorded acts (#5327)
// ---------------------------------------------------------------------------

const RECORDED_ACTS_URL = '/api/magic/recorded-acts/';

/**
 * GET /api/magic/recorded-acts/?character_sheet=<id> (#5327): the acts the character has not
 * marked yet and can still point at, newest first, each with the resonances the situation
 * suggested. Owner or staff only.
 */
export async function getRecordedActs(characterSheetId: number): Promise<RecordedAct[]> {
  const res = await apiFetch(`${RECORDED_ACTS_URL}?character_sheet=${characterSheetId}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load your acts');
  const page = (await res.json()) as { results: RecordedAct[] };
  return page.results;
}

// ---------------------------------------------------------------------------
// Feeling (#5614)
// ---------------------------------------------------------------------------

const MOOD_CHOICES_URL = '/api/magic/mood-choices/';

/**
 * GET /api/magic/mood-choices/?character_sheet=<id> (#5614): each word the Feeling row offers,
 * with what one level costs her, the resonances it kindles, the depth she carries and the cap.
 * One page holds every word. Owner or staff only.
 */
export async function getMoodChoices(characterSheetId: number): Promise<MoodChoice[]> {
  const res = await apiFetch(`${MOOD_CHOICES_URL}?character_sheet=${characterSheetId}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load feelings');
  const page = (await res.json()) as { results: MoodChoice[] };
  return page.results;
}

// ---------------------------------------------------------------------------
// Reflections (#5124)
// ---------------------------------------------------------------------------

const REFLECTABLES_URL = '/api/magic/reflectables/';

/**
 * GET /api/magic/reflectables/?character_sheet=<id> (#5124): what the character can reflect
 * on now, the resonance unsettling them first, then each kindled deed not yet reflected on.
 * Owner only.
 */
export async function getReflectionOptions(characterSheetId: number): Promise<ReflectionOption[]> {
  const res = await apiFetch(`${REFLECTABLES_URL}?character_sheet=${characterSheetId}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load what you can reflect on');
  const page = (await res.json()) as { results: ReflectionOption[] };
  return page.results;
}

// ---------------------------------------------------------------------------
// Sineating by pose (#5177)
// ---------------------------------------------------------------------------

const SINEATING_OPTIONS_URL = '/api/magic/sineating-options/';

/**
 * GET /api/magic/sineating-options/?character_sheet=<id>: every Sineater present the
 * character can entreat, and every plea they can answer. Only a character the caller plays.
 */
export async function getSineatingOptions(characterSheetId: number): Promise<SineatingOption[]> {
  const res = await apiFetch(`${SINEATING_OPTIONS_URL}?character_sheet=${characterSheetId}`);
  if (!res.ok) await readErrorDetail(res, 'Failed to load Sineating options');
  const page = (await res.json()) as { results: SineatingOption[] };
  return page.results;
}

/**
 * POST /api/magic/soul-tether/sineating/decline/: the Sineater turns a waiting plea down.
 * Answers `{detail}`, the line the Sineater is told.
 */
export async function declineSineating(body: SineatingDeclineRequest): Promise<{ detail: string }> {
  const res = await apiFetch(`${SOUL_TETHER_URL}/sineating/decline/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to decline the plea');
  return res.json() as Promise<{ detail: string }>;
}

// ---------------------------------------------------------------------------
// Thread perks (#4458)
//
// Every call names the thread's owner with `?character_sheet=`: a player with alts reads and
// changes the perks of the thread's own owner, never the tab's character by default.
// ---------------------------------------------------------------------------

/**
 * GET /api/magic/thread-perks/?thread=<id>
 *
 * One thread's perk points, the perks it holds and the perks it is offered. Not paginated.
 */
export async function getThreadPerks(
  threadId: number,
  characterSheetId: number
): Promise<ThreadPerkList> {
  const res = await apiFetch(
    aboutSheet(`${THREAD_PERKS_URL}/?thread=${threadId}`, characterSheetId)
  );
  if (!res.ok) await readErrorDetail(res, 'Failed to load thread perks');
  return res.json() as Promise<ThreadPerkList>;
}

/**
 * GET /api/magic/thread-perks/held/?character_sheet=<id>
 *
 * Every held perk on the character's live threads, one group per thread. Owner only.
 */
export async function getHeldPerks(characterSheetId: number): Promise<HeldThreadPerks[]> {
  const res = await apiFetch(aboutSheet(`${THREAD_PERKS_URL}/held/`, characterSheetId));
  if (!res.ok) await readErrorDetail(res, 'Failed to load held perks');
  return res.json() as Promise<HeldThreadPerks[]>;
}

/**
 * POST /api/magic/thread-perks/buy/ (201). A refusal is a 400 with `{detail}`; a too-long
 * custom name or description is a 400 field error.
 */
export async function buyThreadPerk(
  characterSheetId: number,
  body: BuyThreadPerkRequest
): Promise<ThreadPerkResult> {
  const res = await apiFetch(aboutSheet(`${THREAD_PERKS_URL}/buy/`, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to buy the perk');
  return res.json() as Promise<ThreadPerkResult>;
}

/** POST /api/magic/thread-perks/<holding_id>/refund/ (200). A refusal is a 400 with `{detail}`. */
export async function refundThreadPerk(
  characterSheetId: number,
  holdingId: number
): Promise<ThreadPerkResult> {
  const res = await apiFetch(
    aboutSheet(`${THREAD_PERKS_URL}/${holdingId}/refund/`, characterSheetId),
    {
      method: 'POST',
      headers: jsonHeaders(),
    }
  );
  if (!res.ok) await readErrorDetail(res, 'Failed to refund the perk');
  return res.json() as Promise<ThreadPerkResult>;
}

/** POST /api/magic/thread-perks/<holding_id>/rename/ (200). Blank fields show staff's text. */
export async function renameThreadPerk(
  characterSheetId: number,
  holdingId: number,
  body: RenameThreadPerkRequest
): Promise<ThreadPerkResult> {
  const res = await apiFetch(
    aboutSheet(`${THREAD_PERKS_URL}/${holdingId}/rename/`, characterSheetId),
    {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(body),
    }
  );
  if (!res.ok) await readErrorDetail(res, 'Failed to save the perk');
  return res.json() as Promise<ThreadPerkResult>;
}

/** POST /api/magic/thread-perks/preview/. How typed texts read on the persona worn now. */
export async function previewThreadPerk(
  characterSheetId: number,
  body: PreviewThreadPerkRequest
): Promise<PerkPreview> {
  const res = await apiFetch(aboutSheet(`${THREAD_PERKS_URL}/preview/`, characterSheetId), {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to preview the perk');
  return res.json() as Promise<PerkPreview>;
}

/** POST /api/magic/thread-perks/<holding_id>/show/. Switches a perk on or off for a persona. */
export async function showThreadPerk(
  characterSheetId: number,
  holdingId: number,
  body: ShowThreadPerkRequest
): Promise<void> {
  const res = await apiFetch(
    aboutSheet(`${THREAD_PERKS_URL}/${holdingId}/show/`, characterSheetId),
    {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(body),
    }
  );
  if (!res.ok) await readErrorDetail(res, 'Failed to save the perk');
}

/** GET /api/magic/mage-scars/, every page. The Mage Scars of the account's characters. */
export async function getMageScars(): Promise<MageScar[]> {
  return fetchAllPages<MageScar>(`${MAGE_SCARS_URL}/`, 'Failed to load Mage Scars');
}

/** POST /api/magic/mage-scars/<id>/look/. */
export async function setMageScarLook(
  scarId: number,
  body: MageScarLookPayload
): Promise<MageScar> {
  const res = await apiFetch(`${MAGE_SCARS_URL}/${scarId}/look/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to save the Mage Scar');
  return res.json() as Promise<MageScar>;
}
