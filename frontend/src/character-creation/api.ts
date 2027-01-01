/**
 * Character Creation API functions
 */

import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';
import type { StaffEditBody } from '@/character_sheets/api';
import type { components } from '@/generated/api';
import type { PaginatedResponse } from '@/shared/types';
import type {
  Affinity,
  ApplicationComment,
  BeatPoolEntry,
  Beginnings,
  Build,
  CGCombatStyleOption,
  CGExplanations,
  CGGiftOption,
  CGPointBudget,
  CGPointsBreakdown,
  CGTechniqueOption,
  CharacterDraft,
  CharacterDraftUpdate,
  ClaimKinRelation,
  DraftApplication,
  DraftApplicationDetail,
  DraftColoring,
  DraftStrikingFeature,
  EffectType,
  Facet,
  FacetMatch,
  Family,
  FamilySlots,
  FormOptionsResponse,
  GenderOption,
  GiftDetail,
  GiftListItem,
  GlimpseTagOption,
  HeightBand,
  NamingRitualConfig,
  OfferChapter,
  OffersResponse,
  Path,
  PathSkillSuggestion,
  PerspectiveEntry,
  Resonance,
  Restriction,
  Skill,
  SkillPointBudget,
  Species,
  StartingArea,
  StatDefinition,
  TarotCard,
  Technique,
  TechniquePersonalizationOptions,
  TechniqueStyle,
  Tradition,
  Vacancy,
  WaitingSheetPayload,
  WorshippedBeingRef,
} from './types';

const BASE_URL = '/api/character-creation';
const TRAITS_URL = '/api/traits';
const ROSTER_URL = '/api/roster';
const FORMS_URL = '/api/forms';

export async function getCGExplanations(): Promise<CGExplanations> {
  const res = await apiFetch(`${BASE_URL}/explanations/`);
  if (!res.ok) {
    throw new Error('Failed to load CG explanations');
  }
  return res.json();
}

export async function getStartingAreas(): Promise<StartingArea[]> {
  const res = await apiFetch(`${BASE_URL}/starting-areas/`);
  if (!res.ok) {
    throw new Error('Failed to load starting areas');
  }
  return res.json();
}

export async function getBeginnings(areaId: number): Promise<Beginnings[]> {
  const res = await apiFetch(`${BASE_URL}/beginnings/?starting_area=${areaId}`);
  if (!res.ok) {
    throw new Error('Failed to load beginnings options');
  }
  return res.json();
}

export async function getGenders(): Promise<GenderOption[]> {
  const res = await apiFetch(`${BASE_URL}/genders/`);
  if (!res.ok) {
    throw new Error('Failed to load gender options');
  }
  return res.json();
}

export async function getWorshippedBeings(): Promise<WorshippedBeingRef[]> {
  // Paginated endpoint (#2355); the catalog is small, one page suffices for CG.
  const res = await apiFetch('/api/worship/beings/?page_size=100');
  if (!res.ok) {
    throw new Error('Failed to load worshipped beings');
  }
  const data = await res.json();
  return data.results;
}

export async function getSpecies(): Promise<Species[]> {
  // Fetch playable species (those without children) for CG selection
  // This includes both top-level playable species (e.g., Human) and subspecies (e.g., Rex'alfar)
  const res = await apiFetch(`${BASE_URL}/species/?is_playable=true`);
  if (!res.ok) {
    throw new Error('Failed to load species');
  }
  return res.json();
}

export async function getPaths(beginningId?: number): Promise<Path[]> {
  // Fetch active Prospect-stage paths for CG selection. `beginning_id` never narrows the
  // list: it tells the server whose Traditions to test each path's gifts against (#5197).
  const query = beginningId ? `?beginning_id=${beginningId}` : '';
  const res = await apiFetch(`${BASE_URL}/paths/${query}`);
  if (!res.ok) {
    throw new Error('Failed to load paths');
  }
  return res.json();
}

export async function getTarotCards(): Promise<TarotCard[]> {
  const res = await apiFetch(`${BASE_URL}/tarot-cards/`);
  if (!res.ok) throw new Error('Failed to load tarot cards');
  return res.json();
}

export async function getNamingRitualConfig(): Promise<NamingRitualConfig> {
  const res = await apiFetch(`${BASE_URL}/naming-ritual-config/`);
  if (!res.ok) throw new Error('Failed to load naming ritual config');
  return res.json();
}

export async function getFamilies(areaId: number, kindIds: number[] = []): Promise<Family[]> {
  const params = new URLSearchParams({ area_id: String(areaId) });
  kindIds.forEach((id) => params.append('kind', String(id)));
  const res = await apiFetch(`${BASE_URL}/families/?${params}`);
  if (!res.ok) {
    throw new Error('Failed to load families');
  }
  return res.json();
}

export async function getDraft(): Promise<CharacterDraft | null> {
  const res = await apiFetch(`${BASE_URL}/drafts/`);
  if (!res.ok) {
    throw new Error('Failed to load draft');
  }
  const drafts = await res.json();

  // User can only have one draft, return first or null
  if (drafts.length > 1 && import.meta.env.DEV) {
    console.warn(
      `Multiple drafts found (${drafts.length}). User should only have one draft.`,
      drafts
    );
  }

  return drafts.length > 0 ? drafts[0] : null;
}

/**
 * PATCH /api/character-creation/drafts/{id}/staff-edit/ (#6198): staff change the draft from
 * its waiting sheet while they review it, under the finished sheet's edit keys. Answers
 * with the refreshed waiting sheet.
 */
export async function patchDraftStaffEdit(
  draftId: number,
  body: StaffEditBody
): Promise<WaitingSheetPayload> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/staff-edit/`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'The edit was not saved.');
  return res.json();
}

/**
 * GET /api/character-creation/drafts/{id}/sheet/ (#5206): the waiting sheet. Null on 404,
 * which the server answers for a draft that is not the caller's (staff excepted) or whose
 * application is not submitted, in review or sent back.
 */
export async function fetchWaitingSheet(draftId: number): Promise<WaitingSheetPayload | null> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/sheet/`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error('Failed to load the waiting sheet');
  return res.json();
}

/**
 * GET /api/character-creation/drafts/{id}/review/ (#5203): the whole character for the
 * Review stage, the waiting sheet's payload at any point in creation.
 */
export async function fetchReviewSheet(draftId: number): Promise<WaitingSheetPayload> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/review/`);
  if (!res.ok) throw new Error('Failed to load the whole character');
  return res.json();
}

export async function createDraft(): Promise<CharacterDraft> {
  const res = await apiFetch(`${BASE_URL}/drafts/`, {
    method: 'POST',
  });
  if (!res.ok) {
    throw new Error('Failed to create draft');
  }
  return res.json();
}

/** Said when a save fails and the server gave no sentence of its own. */
export const DRAFT_NOT_SAVED = 'That did not save. Try again.';

export async function updateDraft(
  draftId: number,
  data: CharacterDraftUpdate
): Promise<CharacterDraft> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  // The server's own sentence for a refused save rides the error (`ApiError`, #5381): a
  // refused `draft_data` arrives as `fieldErrors.draft_data`.
  if (!res.ok) await throwApiError(res, DRAFT_NOT_SAVED);
  return res.json();
}

export async function deleteDraft(draftId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    throw new Error('Failed to delete draft');
  }
}

/** A CG-authored body marking (#2985) — materialized onto the character at finalization. */
export interface DraftMarking {
  id: number;
  body_region: string;
  kind: string;
  name: string;
  description: string;
}

export type DraftMarkingCreate = Omit<DraftMarking, 'id'>;

export async function listDraftMarkings(): Promise<DraftMarking[]> {
  const res = await apiFetch(`${BASE_URL}/draft-markings/`);
  if (!res.ok) {
    throw new Error('Failed to load markings');
  }
  return res.json();
}

export async function createDraftMarking(data: DraftMarkingCreate): Promise<DraftMarking> {
  const res = await apiFetch(`${BASE_URL}/draft-markings/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    throw new Error('Failed to add marking');
  }
  return res.json();
}

export async function deleteDraftMarking(markingId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/draft-markings/${markingId}/`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    throw new Error('Failed to remove marking');
  }
}

/** Change a draft marking's description (#5283: a striking feature's row edits it). */
export async function updateDraftMarking(
  markingId: number,
  data: Partial<DraftMarkingCreate>
): Promise<DraftMarking> {
  const res = await apiFetch(`${BASE_URL}/draft-markings/${markingId}/`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    throw new Error('Failed to save marking');
  }
  return res.json();
}

/**
 * What a striking feature's row sends (#5283): the feature it sits on, a form trait or
 * one of the draft's markings, and its quality. The description is not sent here; it is
 * the trait's descriptor or the marking's own description.
 */
export interface StrikingFeatureWrite {
  trait?: number | null;
  marking?: number | null;
  quality?: string;
}

async function writeStrikingFeature(
  url: string,
  method: 'POST' | 'PATCH',
  data: StrikingFeatureWrite
): Promise<DraftStrikingFeature> {
  const res = await apiFetch(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    throw new Error('Failed to save the striking feature');
  }
  return res.json();
}

export function createStrikingFeature(data: StrikingFeatureWrite): Promise<DraftStrikingFeature> {
  return writeStrikingFeature(`${BASE_URL}/draft-striking-features/`, 'POST', data);
}

export function updateStrikingFeature(
  rowId: number,
  data: StrikingFeatureWrite
): Promise<DraftStrikingFeature> {
  return writeStrikingFeature(`${BASE_URL}/draft-striking-features/${rowId}/`, 'PATCH', data);
}

/**
 * One color as the Customize panel asks for it (#5611): a listed option at one of its
 * shades, or an exact color off the wheel, which the server names.
 */
export interface ColorWrite {
  option?: number;
  shade?: string;
  color_hex?: string;
  description?: string;
}

/** A feature's whole coloring. A save replaces what the feature held. */
export interface DraftColoringWrite {
  trait: number;
  base: ColorWrite;
  pattern?: string;
  second?: ColorWrite | null;
}

/** What the page prints when a coloring's save fails with no refusal from the server. */
export const SAVE_FAILED = 'The color did not save. Try again.';

/**
 * Save a feature's coloring. The server names each color and answers with the words;
 * it refuses a color the character may not have, and the error then carries its words.
 */
export async function saveDraftColoring(data: DraftColoringWrite): Promise<DraftColoring> {
  const res = await apiFetch(`${BASE_URL}/draft-colorings/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const body: unknown = await res.json().catch(() => null);
    const refused = (body as { color?: string[] } | null)?.color?.[0];
    throw new Error(refused ?? SAVE_FAILED);
  }
  return res.json();
}

export async function deleteStrikingFeature(rowId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/draft-striking-features/${rowId}/`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    throw new Error('Failed to remove the striking feature');
  }
}

export async function submitDraftForReview(
  draftId: number,
  submissionNotes: string
): Promise<DraftApplication> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/submit/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ submission_notes: submissionNotes }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to submit draft');
  return res.json();
}

export async function addToRoster(
  draftId: number
): Promise<{ character_id: number; message: string }> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/add-to-roster/`, {
    method: 'POST',
  });
  if (!res.ok) await throwApiError(res, 'Failed to add to roster');
  return res.json();
}

/** Body for POST .../drafts/{id}/finalize-gm/ (#3268). */
export interface FinalizeForTablePayload {
  target_table: number;
  story_title: string;
  story_description?: string;
  /** Land on the NPC shelf, tenure-bound to the requester, instead of Available (#3426). */
  claim_as_npc?: boolean;
}

/** 201 response from POST .../drafts/{id}/finalize-gm/. */
export interface FinalizeForTableResponse {
  character_id: number;
  roster_entry_id: number;
  story_id: number;
  message: string;
}

/**
 * POST /api/character-creation/drafts/{id}/finalize-gm/
 * A player-GM finalizes their own completed draft directly onto the
 * Available roster for a table they own, minting a story tied to it
 * (#3268). Non-staff equivalent of `addToRoster` — errors surface a
 * `{detail}` string (incomplete draft, missing table ownership, or a
 * finalize-time validation failure), which the caller should render
 * verbatim via `ApiError.detail`/`message`.
 */
export async function finalizeDraftForTable(
  draftId: number,
  payload: FinalizeForTablePayload
): Promise<FinalizeForTableResponse> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/finalize-gm/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) await throwApiError(res, 'Failed to finalize character for your table');
  return res.json();
}

export async function canCreateCharacter(): Promise<{ can_create: boolean; reason: string }> {
  const res = await apiFetch(`${BASE_URL}/can-create/`);
  if (!res.ok) {
    throw new Error('Failed to check creation eligibility');
  }
  return res.json();
}

// CG Points Budget
export async function getCGPointBudget(): Promise<CGPointBudget> {
  const res = await apiFetch(`${BASE_URL}/cg-budgets/`);
  if (!res.ok) {
    throw new Error('Failed to load CG point budget');
  }
  const budgets = await res.json();
  return budgets.length > 0
    ? budgets[0]
    : { id: 0, name: 'Default', starting_points: 100, xp_conversion_rate: 2, is_active: true };
}

export async function getDraftCGPoints(draftId: number): Promise<CGPointsBreakdown> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/cg-points/`);
  if (!res.ok) {
    throw new Error('Failed to load CG points breakdown');
  }
  return res.json();
}

// Distinctions are offered by CG chapter, not a standalone stage (#3675).
export async function getDraftOffers(
  draftId: number,
  chapter: OfferChapter
): Promise<OffersResponse> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/offers/?chapter=${chapter}`);
  if (!res.ok) {
    throw new Error('Failed to load chapter offers');
  }
  return res.json();
}

/** The Backgrounds beat pool as this draft meets it (#4124). */
/**
 * POST /api/character-creation/drafts/{id}/load-default-life/ (#4865): the beginning's
 * suggested life as picks, once per beginning (the server's `life_loaded_for` stamp guards
 * a life the player edited or cleared). Answers with the draft.
 */
export async function loadDefaultLife(draftId: number): Promise<CharacterDraft> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/load-default-life/`, {
    method: 'POST',
  });
  if (!res.ok) await throwApiError(res, 'Failed to load the suggested life');
  return res.json();
}

/** POST /api/character-creation/drafts/{id}/clear-life/ (#4865): Start blank. Answers with the draft. */
export async function clearLife(draftId: number): Promise<CharacterDraft> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/clear-life/`, { method: 'POST' });
  if (!res.ok) await throwApiError(res, 'Failed to clear the life');
  return res.json();
}

export async function getDraftBeats(draftId: number): Promise<BeatPoolEntry[]> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/beats/`);
  if (!res.ok) {
    throw new Error('Failed to load the beats');
  }
  return res.json();
}

// NEW: Family Tree Management
export async function getFamiliesWithOpenKinSlots(areaId?: number): Promise<Family[]> {
  const params = new URLSearchParams({ has_open_kin_slots: 'true' });
  if (areaId) {
    params.append('area_id', areaId.toString());
  }
  const res = await apiFetch(`${ROSTER_URL}/families/?${params}`);
  if (!res.ok) {
    throw new Error('Failed to load families');
  }
  return res.json();
}

export async function getFamilySlots(familyId: number): Promise<FamilySlots> {
  const res = await apiFetch(`${ROSTER_URL}/families/${familyId}/slots/`);
  if (!res.ok) {
    throw new Error('Failed to load family positions');
  }
  return res.json();
}

// NEW: Height Bands and Builds for Appearance stage
export async function getHeightBands(): Promise<HeightBand[]> {
  const res = await apiFetch(`${FORMS_URL}/height-bands/`);
  if (!res.ok) {
    throw new Error('Failed to load height bands');
  }
  return res.json();
}

export async function getBuilds(): Promise<Build[]> {
  const res = await apiFetch(`${FORMS_URL}/builds/`);
  if (!res.ok) {
    throw new Error('Failed to load builds');
  }
  return res.json();
}

export async function getFormOptions(
  speciesId: number,
  draftId?: number
): Promise<FormOptionsResponse> {
  const suffix = draftId ? `?draft=${draftId}` : '';
  const res = await apiFetch(`${BASE_URL}/form-options/${speciesId}/${suffix}`);
  if (!res.ok) {
    throw new Error('Failed to load form options');
  }
  return res.json();
}

// Stat definitions for Attributes stage
export async function getStatDefinitions(): Promise<StatDefinition[]> {
  const res = await apiFetch(`${TRAITS_URL}/stat-definitions/`);
  if (!res.ok) {
    throw new Error('Failed to load stat definitions');
  }
  return res.json();
}

// =============================================================================
// Magic System API
// =============================================================================

const MAGIC_URL = '/api/magic';

export async function getAffinities(): Promise<Affinity[]> {
  const res = await apiFetch(`${MAGIC_URL}/affinities/`);
  if (!res.ok) {
    throw new Error('Failed to load affinities');
  }
  return res.json();
}

export async function getResonances(): Promise<Resonance[]> {
  const res = await apiFetch(`${MAGIC_URL}/resonances/`);
  if (!res.ok) {
    throw new Error('Failed to load resonances');
  }
  return res.json();
}

export async function getGifts(): Promise<GiftListItem[]> {
  // GiftViewSet is paginated (#4669): the body is {count, next, previous, results}.
  // Gift catalog is small; one page of 100 covers it, as getWorshippedBeings does.
  const res = await apiFetch(`${MAGIC_URL}/gifts/?page_size=100`);
  if (!res.ok) {
    throw new Error('Failed to load gifts');
  }
  const data = await res.json();
  return data.results;
}

export async function getGift(giftId: number): Promise<GiftDetail> {
  const res = await apiFetch(`${MAGIC_URL}/gifts/${giftId}/`);
  if (!res.ok) {
    throw new Error('Failed to load gift details');
  }
  return res.json();
}

// =============================================================================
// CG Gift/Technique Option API (GiftStage funnel, #2426 Task 10)
// =============================================================================

export async function getCGGifts(draftId: number): Promise<CGGiftOption[]> {
  const res = await apiFetch(`${BASE_URL}/gifts/?draft_id=${draftId}`);
  if (!res.ok) {
    throw new Error('Failed to load gift options');
  }
  return res.json();
}

/** The combat styles the draft's Tradition teaches (#4921); empty when it teaches none. */
export async function getCGCombatStyles(draftId: number): Promise<CGCombatStyleOption[]> {
  const res = await apiFetch(`${BASE_URL}/combat-styles/?draft_id=${draftId}`);
  if (!res.ok) {
    throw new Error('Failed to load combat styles');
  }
  return res.json();
}

export async function getCGTechniqueOptions(
  draftId: number,
  giftId: number
): Promise<CGTechniqueOption[]> {
  const res = await apiFetch(
    `${BASE_URL}/technique-options/?draft_id=${draftId}&gift_id=${giftId}`
  );
  if (!res.ok) {
    throw new Error('Failed to load technique options');
  }
  return res.json();
}

/**
 * The "make it yours" options (perks, forms, prices) for every technique
 * the draft has chosen so far (#4099).
 */
export async function getPersonalizationOptions(
  draftId: number
): Promise<TechniquePersonalizationOptions[]> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/personalization-options/`);
  if (!res.ok) {
    throw new Error('Failed to load personalization options');
  }
  return res.json();
}

// =============================================================================
// Glimpse Tag Catalog API (guided Glimpse flow, #2427)
// =============================================================================

export async function getGlimpseTags(pathId?: number): Promise<GlimpseTagOption[]> {
  const params = pathId ? `?path_id=${pathId}` : '';
  const res = await apiFetch(`${BASE_URL}/glimpse-tags/${params}`);
  if (!res.ok) {
    throw new Error('Failed to load glimpse tags');
  }
  return res.json();
}

// =============================================================================
// Origin Template Catalog API (guided origin-story flow, #2478)
// =============================================================================

// =============================================================================
// Vacancies (openings on a staff family, priced for the draft, #3648)
// =============================================================================

export async function getVacancies(draftId: number, organizationId?: number): Promise<Vacancy[]> {
  const params = new URLSearchParams({ draft: String(draftId) });
  if (organizationId !== undefined) {
    params.set('organization', String(organizationId));
  }
  const res = await apiFetch(`${BASE_URL}/vacancies/?${params.toString()}`);
  if (!res.ok) {
    throw new Error('Failed to load vacancies');
  }
  return res.json();
}

// =============================================================================
// Perspective Entry API (CG wizard perspective panels, #3281)
// =============================================================================

export async function getBeginningsPerspectives(beginningId: number): Promise<PerspectiveEntry[]> {
  const res = await apiFetch(`${BASE_URL}/beginnings/${beginningId}/perspectives/`);
  if (!res.ok) {
    throw new Error('Failed to load perspectives');
  }
  return res.json();
}

export async function getTraditionPerspectives(traditionId: number): Promise<PerspectiveEntry[]> {
  const res = await apiFetch(`${BASE_URL}/traditions/${traditionId}/perspectives/`);
  if (!res.ok) {
    throw new Error('Failed to load perspectives');
  }
  return res.json();
}

// =============================================================================
// NEW Magic System API (Build-Your-Own)
// =============================================================================

/**
 * Get all technique styles.
 */
export async function getTechniqueStyles(): Promise<TechniqueStyle[]> {
  const res = await apiFetch(`${MAGIC_URL}/styles/`);
  if (!res.ok) {
    throw new Error('Failed to load technique styles');
  }
  return res.json();
}

/**
 * Get all effect types.
 */
export async function getEffectTypes(): Promise<EffectType[]> {
  const res = await apiFetch(`${MAGIC_URL}/effect-types/`);
  if (!res.ok) {
    throw new Error('Failed to load effect types');
  }
  return res.json();
}

/**
 * Get all restrictions, optionally filtered by effect type.
 */
export async function getRestrictions(effectTypeId?: number): Promise<Restriction[]> {
  const params = effectTypeId ? `?allowed_effect_types=${effectTypeId}` : '';
  const res = await apiFetch(`${MAGIC_URL}/restrictions/${params}`);
  if (!res.ok) {
    throw new Error('Failed to load restrictions');
  }
  return res.json();
}

export interface ConsequencePoolCatalogEntry {
  id: number;
  name: string;
  description: string;
}

/**
 * Get all consequence pool catalog entries.
 */
export async function getConsequencePoolCatalog(): Promise<ConsequencePoolCatalogEntry[]> {
  const res = await apiFetch(`${MAGIC_URL}/consequence-pool-catalog/`);
  if (!res.ok) {
    throw new Error('Failed to load consequence pool catalog');
  }
  return res.json();
}

/**
 * Create a new gift.
 */
export async function createGift(data: {
  name: string;
  resonance_ids: number[];
  description: string;
}): Promise<GiftDetail> {
  const res = await apiFetch(`${MAGIC_URL}/gifts/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw new Error(error.detail || 'Failed to create gift');
  }
  return res.json();
}

/**
 * Create a new technique.
 */
export async function createTechnique(data: {
  name: string;
  gift: number;
  style: number;
  effect_type: number;
  restriction_ids?: number[];
  level: number;
  description: string;
}): Promise<Technique> {
  const res = await apiFetch(`${MAGIC_URL}/techniques/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw new Error(error.detail || 'Failed to create technique');
  }
  return res.json();
}

/**
 * Update a technique.
 */
export async function updateTechnique(
  techniqueId: number,
  data: Partial<{
    name: string;
    style: number;
    effect_type: number;
    restriction_ids: number[];
    level: number;
    description: string;
  }>
): Promise<Technique> {
  const res = await apiFetch(`${MAGIC_URL}/techniques/${techniqueId}/`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    throw new Error('Failed to update technique');
  }
  return res.json();
}

/**
 * Delete a technique.
 */
export async function deleteTechnique(techniqueId: number): Promise<void> {
  const res = await apiFetch(`${MAGIC_URL}/techniques/${techniqueId}/`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    throw new Error('Failed to delete technique');
  }
}

// =============================================================================
// Skills System API
// =============================================================================

const SKILLS_URL = '/api/skills';

/**
 * Get all skills with their specializations.
 */
export async function getSkillsWithSpecializations(): Promise<Skill[]> {
  const res = await apiFetch(`${SKILLS_URL}/skills/with_specializations/`);
  if (!res.ok) {
    throw new Error('Failed to load skills');
  }
  return res.json();
}

/**
 * Get skill point budget configuration.
 */
export async function getSkillPointBudget(): Promise<SkillPointBudget> {
  const res = await apiFetch(`${SKILLS_URL}/skill-budget/`);
  if (!res.ok) {
    throw new Error('Failed to load skill point budget');
  }
  return res.json();
}

/**
 * Get skill suggestions for a specific path.
 */
export async function getPathSkillSuggestions(pathId: number): Promise<PathSkillSuggestion[]> {
  const res = await apiFetch(`${SKILLS_URL}/path-skill-suggestions/?character_path=${pathId}`);
  if (!res.ok) {
    throw new Error('Failed to load path skill suggestions');
  }
  return res.json();
}

// =============================================================================
// Facet API (Magic System)
// =============================================================================

/**
 * Get all facets (flat list).
 */
export async function getFacets(): Promise<Facet[]> {
  const res = await apiFetch(`${MAGIC_URL}/facets/`);
  if (!res.ok) throw new Error('Failed to load facets');
  return res.json();
}

/** The facets a spelling is near (same key, a shared stem, one edit apart; aliases count). */
export async function getNearFacets(name: string): Promise<Facet[]> {
  const res = await apiFetch(`${MAGIC_URL}/facets/near/?name=${encodeURIComponent(name)}`);
  if (!res.ok) throw new Error('Failed to look up facets');
  return res.json();
}

/**
 * Staff name a facet (#4197). A spelling that already resolves, by a facet's own name or
 * an alias, answers that facet with `matched: true` instead of a near-duplicate.
 */
export async function createFacet(name: string): Promise<FacetMatch> {
  const res = await apiFetch(`${MAGIC_URL}/facets/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  });
  if (!res.ok) await throwApiError(res, 'The facet could not be created.');
  return res.json();
}

// =============================================================================
// Traditions API
// =============================================================================

export async function getTraditions(beginningId: number, pathId?: number): Promise<Tradition[]> {
  // `path_id` never narrows the list: it tells the server which Path to test each
  // Tradition's gifts on (#5197).
  const path = pathId ? `&path_id=${pathId}` : '';
  const res = await apiFetch(`${BASE_URL}/traditions/?beginning_id=${beginningId}${path}`);
  if (!res.ok) {
    throw new Error('Failed to load traditions');
  }
  return res.json();
}

export async function selectTradition(
  draftId: number,
  traditionId: number | null
): Promise<CharacterDraft> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/select-tradition/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tradition_id: traditionId }),
  });
  if (!res.ok) {
    throw new Error('Failed to select tradition');
  }
  return res.json();
}

// =============================================================================
// Application Review System API
// =============================================================================

// Player-facing
export async function unsubmitDraft(draftId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/unsubmit/`, { method: 'POST' });
  if (!res.ok) await throwApiError(res, 'Failed to un-submit draft');
}

export async function resubmitDraft(draftId: number, comment?: string): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/resubmit/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ comment: comment ?? '' }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to resubmit draft');
}

export async function withdrawDraft(draftId: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/withdraw/`, { method: 'POST' });
  if (!res.ok) await throwApiError(res, 'Failed to withdraw draft');
}

export async function getDraftApplication(draftId: number): Promise<DraftApplicationDetail | null> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/application/`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error('Failed to load application');
  return res.json();
}

export async function addDraftComment(draftId: number, text: string): Promise<ApplicationComment> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/application/comments/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) throw new Error('Failed to add comment');
  return res.json();
}

// Staff-facing
export async function getApplications(
  statusFilter?: string
): Promise<PaginatedResponse<DraftApplication>> {
  const params = statusFilter ? `?status=${statusFilter}` : '';
  const res = await apiFetch(`${BASE_URL}/applications/${params}`);
  if (!res.ok) throw new Error('Failed to load applications');
  return res.json();
}

export async function getApplicationDetail(id: number): Promise<DraftApplicationDetail> {
  const res = await apiFetch(`${BASE_URL}/applications/${id}/`);
  if (!res.ok) throw new Error('Failed to load application');
  return res.json();
}

export async function claimApplication(id: number): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/applications/${id}/claim/`, { method: 'POST' });
  if (!res.ok) await throwApiError(res, 'Failed to claim application');
}

export async function approveApplication(id: number, comment?: string): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/applications/${id}/approve/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ comment: comment ?? '' }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to approve application');
}

export async function requestApplicationRevisions(id: number, comment: string): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/applications/${id}/request-revisions/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ comment }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to request revisions');
}

export async function denyApplication(id: number, comment: string): Promise<void> {
  const res = await apiFetch(`${BASE_URL}/applications/${id}/deny/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ comment }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to deny application');
}

export async function addStaffComment(id: number, text: string): Promise<ApplicationComment> {
  const res = await apiFetch(`${BASE_URL}/applications/${id}/comments/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) throw new Error('Failed to add comment');
  return res.json();
}

export async function getPendingApplicationCount(): Promise<number> {
  const res = await apiFetch(`${BASE_URL}/applications/pending-count/`);
  if (!res.ok) return 0;
  const data = await res.json();
  return data.count;
}

// ---------------------------------------------------------------------------
// House creator (#1884 Phase D) — CG-defined houses on set-aside titles
// ---------------------------------------------------------------------------

export type ClaimableTitle = components['schemas']['ClaimableTitle'];
export type HouseTemplateOption = components['schemas']['HouseTemplateOption'];
export type HouseClaimStatus = components['schemas']['HouseClaimStatus'];

export interface HouseCharterPick {
  definition: number;
  options: number[];
}

/** One definer-written kin row on the nested claim payload (#3983 Plan B
 * Task 3's `ClaimKinDraftSerializer`). `gender`/`born_into` are FK ids. */
export interface ClaimKinDraft {
  name: string;
  relation: ClaimKinRelation;
  gender: number | null;
  age: number | null;
  is_deceased: boolean;
  born_into: number | null;
  basis: string;
  is_household: boolean;
}

/** One definer-written land holding row on the nested claim payload (#3983
 * Plan B Task 3's `ClaimLandDraftSerializer`). `title` is the held title's
 * id (the claimed seat itself, or a county/barony beneath it); `land_shapes`
 * are shape names, not ids (`ClaimLandDraftSerializer`'s `ListField`). */
export interface ClaimLandDraft {
  title: number;
  land_name: string;
  description: string;
  hall_name: string;
  land_shapes: string[];
}

/** One definer-written day of remembrance (#4206): an IC month and day, a name,
 * the house's prose. Mirrors `ClaimObservanceDraftSerializer`. */
export interface ClaimObservanceDraft {
  ic_month: number;
  ic_day: number;
  name: string;
  lore: string;
}

export interface HouseClaimPayload {
  title: number;
  template: number;
  house_name: string;
  backstory: string;
  words: string;
  colors: string;
  sigil_description: string;
  observances: ClaimObservanceDraft[];
  facets: HouseCharterPick[];
  mercy: number;
  method: number;
  status: number;
  change: number;
  allegiance: number;
  power: number;
  /**
   * The definer's own relation to the house's head, the household, and the
   * lands/estate the claim carries (#3983 Plan B Task 3's nested payload).
   * Required: `LineageStage.tsx`'s old `HouseDefiningPanel` (the only
   * caller that ever posted a claim without these five) was retired
   * outright by Plan B Task 6 — every remaining caller
   * (`definer/definerDraft.ts`'s `toClaimPayload`) always sets all five.
   */
  founder_relation: ClaimKinRelation;
  founder_is_heir: boolean;
  /** The god picked on the template's patron question, or null (#5110). */
  patron_being_id: number | null;
  kin: ClaimKinDraft[];
  lands: ClaimLandDraft[];
  estate: { name: string; description: string };
}

export async function getClaimableTitles(): Promise<ClaimableTitle[]> {
  const res = await apiFetch(`${BASE_URL}/house-titles/`);
  if (!res.ok) {
    throw new Error('Failed to load claimable titles');
  }
  return res.json();
}

export async function getHouseClaim(draftId: number): Promise<HouseClaimStatus | null> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/house-claim/`);
  if (res.status === 404) {
    return null;
  }
  if (!res.ok) {
    throw new Error('Failed to load house claim');
  }
  return res.json();
}

export async function submitHouseClaim(
  draftId: number,
  payload: HouseClaimPayload
): Promise<HouseClaimStatus> {
  const res = await apiFetch(`${BASE_URL}/drafts/${draftId}/house-claim/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) await throwApiError(res, 'Failed to submit house claim');
  return res.json();
}
