/**
 * Character Creation React Query hooks
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { distinctionKeys } from '@/hooks/useDistinctions';
import { ApiError } from '@/lib/errors';
import type { StaffEditBody } from '@/character_sheets/api';
import { staffKeys } from '@/staff/queries';
import {
  DRAFT_NOT_SAVED,
  patchDraftStaffEdit,
  loadDefaultLife,
  clearLife,
  getDraftBeats,
  addDraftComment,
  addToRoster,
  canCreateCharacter,
  createDraft,
  finalizeDraftForTable,
  getCGExplanations,
  getConsequencePoolCatalog,
  createGift,
  createTechnique,
  deleteDraft,
  deleteTechnique,
  getAffinities,
  getBeginnings,
  getBeginningsPerspectives,
  getBuilds,
  getCGCombatStyles,
  getCGGifts,
  getCGPointBudget,
  getCGTechniqueOptions,
  getDraft,
  getDraftApplication,
  getDraftCGPoints,
  getDraftOffers,
  getEffectTypes,
  createFacet,
  getFacets,
  getNearFacets,
  getFamilies,
  getFamiliesWithOpenKinSlots,
  getClaimableTitles,
  getFamilySlots,
  getHouseClaim,
  getFormOptions,
  getGenders,
  getGift,
  getGifts,
  getGlimpseTags,
  getHeightBands,
  getPaths,
  getPathSkillSuggestions,
  getPersonalizationOptions,
  getResonances,
  getRestrictions,
  getSkillPointBudget,
  getSkillsWithSpecializations,
  getSpecies,
  getStartingAreas,
  getStatDefinitions,
  getNamingRitualConfig,
  getTarotCards,
  getTechniqueStyles,
  getTraditionPerspectives,
  getTraditions,
  getVacancies,
  getWorshippedBeings,
  resubmitDraft,
  selectTradition,
  submitDraftForReview,
  unsubmitDraft,
  updateDraft,
  updateTechnique,
  withdrawDraft,
  fetchReviewSheet,
  fetchWaitingSheet,
} from './api';
import type { FinalizeForTablePayload } from './api';
import { leadResonanceId } from './resonanceWeights';
import type {
  CharacterDraft,
  CharacterDraftUpdate,
  OfferChapter,
  WaitingSheetPayload,
} from './types';

export const characterCreationKeys = {
  all: ['character-creation'] as const,
  explanations: () => [...characterCreationKeys.all, 'explanations'] as const,
  startingAreas: () => [...characterCreationKeys.all, 'starting-areas'] as const,
  beginnings: (areaId: number) => [...characterCreationKeys.all, 'beginnings', areaId] as const,
  genders: () => [...characterCreationKeys.all, 'genders'] as const,
  worshippedBeings: () => [...characterCreationKeys.all, 'worshipped-beings'] as const,
  species: () => [...characterCreationKeys.all, 'species'] as const,
  paths: (beginningId?: number) =>
    [...characterCreationKeys.all, 'paths', beginningId ?? null] as const,
  cgBudget: () => [...characterCreationKeys.all, 'cg-budget'] as const,
  draftCGPoints: (draftId: number) =>
    [...characterCreationKeys.all, 'draft-cg-points', draftId] as const,
  // Distinctions are offered by CG chapter, not a standalone stage (#3675).
  draftOffers: (draftId: number, chapter: OfferChapter) =>
    [...characterCreationKeys.all, 'draft-offers', draftId, chapter] as const,
  // The Backgrounds beat pool (#4124).
  draftBeats: (draftId: number) => [...characterCreationKeys.all, 'draft-beats', draftId] as const,
  families: (areaId: number) => [...characterCreationKeys.all, 'families', areaId] as const,
  familiesWithOpenKinSlots: (areaId?: number) =>
    [...characterCreationKeys.all, 'families-open', areaId] as const,
  draft: () => [...characterCreationKeys.all, 'draft'] as const,
  canCreate: () => [...characterCreationKeys.all, 'can-create'] as const,
  heightBands: () => [...characterCreationKeys.all, 'height-bands'] as const,
  builds: () => [...characterCreationKeys.all, 'builds'] as const,
  formOptions: (speciesId: number, draftId?: number) =>
    [...characterCreationKeys.all, 'form-options', speciesId, draftId ?? null] as const,
  statDefinitions: () => [...characterCreationKeys.all, 'stat-definitions'] as const,
  // Magic system keys
  affinities: () => [...characterCreationKeys.all, 'affinities'] as const,
  resonances: () => [...characterCreationKeys.all, 'resonances'] as const,
  gifts: () => [...characterCreationKeys.all, 'gifts'] as const,
  gift: (giftId: number) => [...characterCreationKeys.all, 'gift', giftId] as const,
  // CG gift/technique options (GiftStage funnel, #2426 Task 10)
  cgGifts: (draftId: number) => [...characterCreationKeys.all, 'cg-gifts', draftId] as const,
  cgGiftsFor: (draftId: number, pathId: number | null, traditionId: number | null) =>
    [...characterCreationKeys.cgGifts(draftId), pathId, traditionId] as const,
  // Keyed by tradition too: the styles are the chosen Tradition's (#4921).
  cgCombatStyles: (draftId: number, traditionId: number | null) =>
    [...characterCreationKeys.all, 'cg-combat-styles', draftId, traditionId] as const,
  cgTechniqueOptions: (draftId: number, giftId: number, speciesId?: number | null) =>
    [
      ...characterCreationKeys.all,
      'cg-technique-options',
      draftId,
      giftId,
      speciesId ?? null,
    ] as const,
  // "Make it yours" options for the draft's chosen techniques (#4099). Keyed
  // by resonance + technique ids too, so a resonance change or a technique
  // (de)selection refetches instead of serving stale perk/form offers.
  personalizationOptions: (draftId: number, resonanceId: number | null, techniqueIds: number[]) =>
    [
      ...characterCreationKeys.all,
      'personalization-options',
      draftId,
      resonanceId,
      techniqueIds,
    ] as const,
  // Glimpse tag catalog (guided Glimpse flow, #2427)
  glimpseTags: (pathId?: number) =>
    [...characterCreationKeys.all, 'glimpse-tags', pathId ?? null] as const,
  // Origin template catalog (guided origin-story flow, #2478)
  // Vacancies reachable from the draft, priced for it (#3648)
  vacancies: (draftId: number, organizationId?: number) =>
    [...characterCreationKeys.all, 'vacancies', draftId, organizationId ?? null] as const,
  // Perspective entries (CG wizard perspective panels, #3281)
  beginningsPerspectives: (beginningId: number) =>
    [...characterCreationKeys.all, 'beginnings-perspectives', beginningId] as const,
  traditionPerspectives: (traditionId: number) =>
    [...characterCreationKeys.all, 'tradition-perspectives', traditionId] as const,
  // Build-your-own magic system keys
  techniqueStyles: () => [...characterCreationKeys.all, 'technique-styles'] as const,
  effectTypes: () => [...characterCreationKeys.all, 'effect-types'] as const,
  restrictions: (effectTypeId?: number) =>
    [...characterCreationKeys.all, 'restrictions', effectTypeId] as const,
  techniques: (giftId?: number) => [...characterCreationKeys.all, 'techniques', giftId] as const,
  consequencePoolCatalog: () => [...characterCreationKeys.all, 'consequence-pool-catalog'] as const,
  // Skills system keys
  skills: () => [...characterCreationKeys.all, 'skills'] as const,
  skillBudget: () => [...characterCreationKeys.all, 'skill-budget'] as const,
  pathSkillSuggestions: (pathId: number) =>
    [...characterCreationKeys.all, 'path-skill-suggestions', pathId] as const,
  // Facet keys
  facets: () => [...characterCreationKeys.all, 'facets'] as const,
  // Tradition keys
  traditions: (beginningId: number, pathId?: number) =>
    [...characterCreationKeys.all, 'traditions', beginningId, pathId ?? null] as const,
  // Tarot cards key
  tarotCards: () => [...characterCreationKeys.all, 'tarot-cards'] as const,
  namingRitualConfig: () => [...characterCreationKeys.all, 'naming-ritual-config'] as const,
  // Application key
  application: (draftId: number) => [...characterCreationKeys.all, 'application', draftId] as const,
  // The waiting sheet (#5206)
  waitingSheet: (draftId: number) =>
    [...characterCreationKeys.all, 'waiting-sheet', draftId] as const,
};

export function useCGExplanations() {
  return useQuery({
    queryKey: characterCreationKeys.explanations(),
    queryFn: getCGExplanations,
    staleTime: 5 * 60 * 1000, // 5 minutes — rarely changes
  });
}

export function useStartingAreas() {
  return useQuery({
    queryKey: characterCreationKeys.startingAreas(),
    queryFn: getStartingAreas,
  });
}

export function useBeginnings(areaId: number | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.beginnings(areaId!),
    queryFn: () => getBeginnings(areaId!),
    enabled: !!areaId,
  });
}

export function useGenders() {
  return useQuery({
    queryKey: characterCreationKeys.genders(),
    queryFn: getGenders,
  });
}

export function useWorshippedBeings() {
  return useQuery({
    queryKey: characterCreationKeys.worshippedBeings(),
    queryFn: getWorshippedBeings,
  });
}

export function useSpecies() {
  return useQuery({
    queryKey: characterCreationKeys.species(),
    queryFn: getSpecies,
  });
}

export function usePaths(beginningId?: number) {
  return useQuery({
    queryKey: characterCreationKeys.paths(beginningId),
    queryFn: () => getPaths(beginningId),
  });
}

export function useFamilies(areaId: number | undefined, kindIds: number[] = [], enabled = true) {
  return useQuery({
    queryKey: [...characterCreationKeys.families(areaId!), kindIds],
    queryFn: () => getFamilies(areaId!, kindIds),
    enabled: enabled && areaId !== undefined,
  });
}

/**
 * The waiting sheet (#5206) of a submitted draft. Refreshed by every draft save and
 * application change: `useUpdateDraft` and `useSubmitDraft` name its key, and unsubmit,
 * resubmit and withdraw refresh everything under `characterCreationKeys.all`.
 */
export function useWaitingSheet(draftId: number | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.waitingSheet(draftId ?? 0),
    queryFn: () => fetchWaitingSheet(draftId!),
    enabled: !!draftId,
    // Read again on every open: a claim elsewhere decides whether staff may edit (#6198).
    staleTime: 0,
  });
}

/** Staff save a field of the waiting sheet to the draft (#6198); the answer is the sheet. */
export function useDraftStaffEditMutation(draftId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: StaffEditBody) => patchDraftStaffEdit(draftId, body),
    onSuccess: (sheet: WaitingSheetPayload) => {
      queryClient.setQueryData(characterCreationKeys.waitingSheet(draftId), sheet);
      // The application page's summary reads the same draft.
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : 'The edit was not saved.'),
  });
}

/**
 * The whole character for the Review stage (#5203), at any point in creation. Its key
 * sits under the waiting sheet's, so every save that refreshes the waiting sheet
 * refreshes it too; it is also fetched again each time Review opens.
 */
export function useReviewSheet(draftId: number) {
  return useQuery({
    queryKey: [...characterCreationKeys.waitingSheet(draftId), 'review'] as const,
    queryFn: () => fetchReviewSheet(draftId),
    staleTime: 0,
  });
}

export function useDraft(enabled = true) {
  return useQuery({
    queryKey: characterCreationKeys.draft(),
    queryFn: getDraft,
    enabled,
  });
}

export function useCanCreateCharacter() {
  return useQuery({
    queryKey: characterCreationKeys.canCreate(),
    queryFn: canCreateCharacter,
  });
}

export function useCreateDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createDraft,
    onSuccess: (data) => {
      queryClient.setQueryData(characterCreationKeys.draft(), data);
    },
  });
}

/** Shared mutation key so concurrent draft PATCHes can detect each other. */
export const DRAFT_UPDATE_MUTATION_KEY = ['character-creation', 'update-draft'] as const;

/**
 * The picks a PATCH writes under `<field>_id` and the draft reads back as the
 * bare pk under `<field>` (#5130). The optimistic merge spreads the write keys,
 * so without this a picked seat or opening showed only when the server answered.
 */
const PICKED_BY_ID = [
  ['claimed_kin_slot_id', 'claimed_kin_slot'],
  ['claimed_kin_pool_id', 'claimed_kin_pool'],
  ['selected_vacancy_id', 'selected_vacancy'],
  ['claimed_title_id', 'claimed_title'],
  ['served_house_id', 'served_house'],
] as const;

function optimisticPicks(data: CharacterDraftUpdate): Partial<CharacterDraft> {
  const picks: Partial<CharacterDraft> = {};
  for (const [writeKey, readKey] of PICKED_BY_ID) {
    if (data[writeKey] !== undefined) picks[readKey] = data[writeKey];
  }
  // The server drops a hand-picked seat when a Vacancy is taken; show that at once too.
  if (data.selected_vacancy_id != null) {
    picks.claimed_kin_slot = null;
    picks.claimed_kin_pool = null;
  }
  return picks;
}

const heldCardsKey = (draftId: number) => distinctionKeys.draftDistinctions(draftId);
/** Every chapter's cached offers for one draft. */
const draftOffersPrefix = (draftId: number) =>
  [...characterCreationKeys.all, 'draft-offers', draftId] as const;

/** Saves the draft. ``refusalOnPage``: the caller shows the server's refusal itself. */
export function useUpdateDraft({ refusalOnPage = false } = {}) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: DRAFT_UPDATE_MUTATION_KEY,
    // One save at a time, in the order the player made them. Each statistics save holds the
    // whole spread, so two on their way at once could land in the other order and take back
    // the last click. The optimistic merge below still shows every change at once.
    scope: { id: 'cg-draft-update' },
    mutationFn: ({ draftId, data }: { draftId: number; data: CharacterDraftUpdate }) =>
      updateDraft(draftId, data),
    // Optimistic merge (2026-07 audit): stat +/- clicks and slider drags used
    // to read the pre-response cache, so rapid inputs computed from stale
    // values and lost increments; the UI also rubber-banded when responses
    // landed out of order.
    onMutate: async ({ data }) => {
      await queryClient.cancelQueries({ queryKey: characterCreationKeys.draft() });
      const previous = queryClient.getQueryData<CharacterDraft>(characterCreationKeys.draft());
      if (previous) {
        queryClient.setQueryData<CharacterDraft>(characterCreationKeys.draft(), {
          ...previous,
          ...data,
          ...optimisticPicks(data),
          draft_data: { ...previous.draft_data, ...(data.draft_data ?? {}) },
        } as CharacterDraft);
      }
      return { previous };
    },
    onError: (error, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(characterCreationKeys.draft(), context.previous);
      }
      // The page goes back to what it showed before, so it says why. One line, however many
      // saves fail together. A cut connection has no sentence of the server's to show.
      const refused = error instanceof ApiError;
      if (!(refused && refusalOnPage)) {
        toast.error(refused ? error.message : DRAFT_NOT_SAVED, { id: 'cg-draft-save' });
      }
      // What it showed before may hold another change that failed too: read the draft again.
      if (queryClient.isMutating({ mutationKey: DRAFT_UPDATE_MUTATION_KEY }) <= 1) {
        void queryClient.invalidateQueries({ queryKey: characterCreationKeys.draft() });
      }
    },
    onSuccess: (data) => {
      // Apply the server echo only when this is the LAST in-flight draft
      // mutation — an out-of-order response otherwise snaps newer optimistic
      // values back to older server state.
      const isLast = queryClient.isMutating({ mutationKey: DRAFT_UPDATE_MUTATION_KEY }) <= 1;
      if (isLast) {
        queryClient.setQueryData(characterCreationKeys.draft(), data);
      }
      // The server opens and closes cards with every draft save (#5292), and the draft lets
      // go of a card whose answer is gone. Which answers do that is the server's rule, so
      // both lists are read again after every save: a card kept here after the draft let
      // it go would ride along with the next pick, and that save is refused. The held cards
      // are asked for, never copied from this answer: the draft's stored picks lack fields
      // the list carries. A save of the cards that is out brings the list itself.
      if (!queryClient.isMutating({ mutationKey: distinctionKeys.sync(data.id) })) {
        void queryClient.invalidateQueries({ queryKey: heldCardsKey(data.id) });
      }
      void queryClient.invalidateQueries({ queryKey: draftOffersPrefix(data.id) });
      // Spends recorded in draft_data (species/beginnings/etc.) move the CG
      // point budget — keep the Review page's numbers honest.
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.draftCGPoints(data.id) });
      // A revision shows on the waiting sheet at once (#5206).
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.waitingSheet(data.id) });
    },
  });
}

export function useDeleteDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (draftId: number) => deleteDraft(draftId),
    onSuccess: () => {
      queryClient.setQueryData(characterCreationKeys.draft(), null);
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.canCreate() });
    },
  });
}

export function useSubmitDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ draftId, submissionNotes }: { draftId: number; submissionNotes: string }) =>
      submitDraftForReview(draftId, submissionNotes),
    // Refused or not: the answer can be lost after the server took the character in, and only
    // reading again shows that it is with staff.
    onSettled: (_data, _error, { draftId }) => {
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.draft() });
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.application(draftId) });
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.canCreate() });
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.waitingSheet(draftId) });
    },
  });
}

export function useAddToRoster() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (draftId: number) => addToRoster(draftId),
    onSuccess: () => {
      queryClient.setQueryData(characterCreationKeys.draft(), null);
    },
  });
}

/**
 * POST .../drafts/{id}/finalize-gm/ (#3268). Deliberately does NOT clear the
 * draft cache on success (unlike `useAddToRoster`) — `FinalizeForTableDialog`
 * shows a success panel naming the character before the player navigates
 * away, and nulling the draft here would unmount `ReviewStage` (and the
 * dialog with it) out from under that panel. The dialog clears the draft
 * cache itself once the player dismisses the success view (X/Cancel/Link),
 * plus a belt-and-suspenders unmount-cleanup effect for router navigation
 * (e.g. browser Back) that unmounts the dialog without going through that
 * dismissal path — see `FinalizeForTableDialog`'s effect for the full case.
 */
export function useFinalizeDraftForTable() {
  return useMutation({
    mutationFn: ({ draftId, payload }: { draftId: number; payload: FinalizeForTablePayload }) =>
      finalizeDraftForTable(draftId, payload),
  });
}

// CG Points hooks
export function useCGPointBudget() {
  return useQuery({
    queryKey: characterCreationKeys.cgBudget(),
    queryFn: getCGPointBudget,
  });
}

export function useDraftCGPoints(draftId: number | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.draftCGPoints(draftId!),
    queryFn: () => getDraftCGPoints(draftId!),
    enabled: !!draftId,
  });
}

/**
 * A CG chapter's visible/closed distinction offers (#3675). Every chapter
 * mount (Path/Tradition, Glimpse, Lineage, Appearance, the Actor's Sheet)
 * calls this with its own `chapter` rather than reading a Distinctions stage.
 */
/** The Backgrounds beat pool as the draft meets it (#4124). */
/**
 * The suggested life (#4865): `useLoadDefaultLife` loads the beginning's starred pins as
 * picks (the server loads once per beginning), `useClearLife` empties the life (the
 * "Restart: Clear All Choices" door). Both answer with the draft, which replaces the
 * cache, and refetch what a changed life moves: the draft's distinctions, its beats, the
 * Backgrounds offers and the CG points. Both carry `lifeMutationKey`, so the door can
 * tell that either is in flight.
 */
export const lifeMutationKey = (draftId: number) =>
  [...characterCreationKeys.all, 'life', draftId] as const;

function useLifeMutation(draftId: number, call: (draftId: number) => Promise<CharacterDraft>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: lifeMutationKey(draftId),
    mutationFn: () => call(draftId),
    onSuccess: (draft) => {
      // The action answers with the draft; a test double may answer with nothing, and an
      // empty cache would unmount the stage, so only a real answer replaces it.
      if (draft) queryClient.setQueryData(characterCreationKeys.draft(), draft);
      void queryClient.invalidateQueries({ queryKey: distinctionKeys.draftDistinctions(draftId) });
      void queryClient.invalidateQueries({ queryKey: characterCreationKeys.draftBeats(draftId) });
      // A card in the life can open a line on another stage, so every chapter is read again.
      void queryClient.invalidateQueries({ queryKey: draftOffersPrefix(draftId) });
      void queryClient.invalidateQueries({
        queryKey: characterCreationKeys.draftCGPoints(draftId),
      });
      void queryClient.invalidateQueries({
        queryKey: characterCreationKeys.waitingSheet(draftId),
      });
    },
  });
}

export function useLoadDefaultLife(draftId: number) {
  return useLifeMutation(draftId, loadDefaultLife);
}

export function useClearLife(draftId: number) {
  return useLifeMutation(draftId, clearLife);
}

export function useDraftBeats(draftId: number | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.draftBeats(draftId!),
    queryFn: () => getDraftBeats(draftId!),
    enabled: !!draftId,
  });
}

export function useDraftOffers(
  draftId: number | undefined,
  chapter: OfferChapter,
  options?: { enabled?: boolean }
) {
  return useQuery({
    queryKey: characterCreationKeys.draftOffers(draftId!, chapter),
    queryFn: () => getDraftOffers(draftId!, chapter),
    enabled: !!draftId && (options?.enabled ?? true),
  });
}

// NEW: Family Tree hooks
export function useFamiliesWithOpenKinSlots(areaId?: number) {
  return useQuery({
    queryKey: characterCreationKeys.familiesWithOpenKinSlots(areaId),
    queryFn: () => getFamiliesWithOpenKinSlots(areaId),
  });
}

export function useFamilySlots(familyId: number | undefined) {
  return useQuery({
    queryKey: ['family-slots', familyId],
    queryFn: () => getFamilySlots(familyId!),
    enabled: familyId !== undefined,
  });
}

// NEW: Height Bands and Builds hooks for Appearance stage
export function useHeightBands() {
  return useQuery({
    queryKey: characterCreationKeys.heightBands(),
    queryFn: getHeightBands,
  });
}

export function useBuilds() {
  return useQuery({
    queryKey: characterCreationKeys.builds(),
    queryFn: getBuilds,
  });
}

export function useFormOptions(speciesId: number | undefined, draftId?: number) {
  return useQuery({
    queryKey: characterCreationKeys.formOptions(speciesId!, draftId),
    queryFn: () => getFormOptions(speciesId!, draftId),
    enabled: !!speciesId,
  });
}

// Stat definitions hook for Attributes stage
export function useStatDefinitions() {
  return useQuery({
    queryKey: characterCreationKeys.statDefinitions(),
    queryFn: getStatDefinitions,
  });
}

// =============================================================================
// Magic System hooks
// =============================================================================

export function useAffinities() {
  return useQuery({
    queryKey: characterCreationKeys.affinities(),
    queryFn: getAffinities,
  });
}

export function useResonances() {
  return useQuery({
    queryKey: characterCreationKeys.resonances(),
    queryFn: getResonances,
  });
}

export function useGifts() {
  return useQuery({
    queryKey: characterCreationKeys.gifts(),
    queryFn: getGifts,
  });
}

export function useGift(giftId: number | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.gift(giftId!),
    queryFn: () => getGift(giftId!),
    enabled: !!giftId,
  });
}

/**
 * Gifts pickable for a draft's chosen tradition + path (GiftStage funnel, #2426).
 * Empty until the draft has both a selected tradition and a selected path.
 */
export function useCGGifts(
  draftId: number | undefined,
  pathId?: number | null,
  traditionId?: number | null
) {
  return useQuery({
    // The server answers from the draft's path and tradition, so both are in the key: a
    // change of either asks again (#5198: the list was cached by draft alone and a path
    // change left "No gifts are available" on screen until a reload). The key still starts
    // with `cgGifts(draftId)`, so invalidating that prefix reaches every entry.
    queryKey: characterCreationKeys.cgGiftsFor(draftId!, pathId ?? null, traditionId ?? null),
    queryFn: () => getCGGifts(draftId!),
    enabled: !!draftId,
  });
}

/**
 * The combat styles the draft's chosen Tradition teaches (GiftStage style step, #4921).
 * Off until a Tradition is chosen.
 */
export function useCGCombatStyles(draftId: number | undefined, traditionId: number | null) {
  return useQuery({
    queryKey: characterCreationKeys.cgCombatStyles(draftId!, traditionId),
    queryFn: () => getCGCombatStyles(draftId!),
    enabled: !!draftId && traditionId != null,
  });
}

/**
 * Technique options (pool ∪ tradition grant ∪ species gift) for a draft pick
 * (GiftStage funnel, #2426).
 */
export function useCGTechniqueOptions(
  draftId: number | undefined,
  giftId: number | undefined,
  speciesId?: number | null
) {
  return useQuery({
    queryKey: characterCreationKeys.cgTechniqueOptions(draftId!, giftId!, speciesId),
    queryFn: () => getCGTechniqueOptions(draftId!, giftId!),
    enabled: !!draftId && !!giftId,
  });
}

/**
 * "Make it yours" options for every technique the draft has chosen so far
 * (#4099). Empty (never fetched) until at least one technique is picked.
 */
export function usePersonalizationOptions(draft: CharacterDraft) {
  const ids = draft.draft_data.selected_technique_ids ?? [];
  const resonanceId = leadResonanceId(draft.draft_data.gift_resonance_weights ?? []);
  return useQuery({
    queryKey: characterCreationKeys.personalizationOptions(draft.id, resonanceId, ids),
    queryFn: () => getPersonalizationOptions(draft.id),
    enabled: ids.length > 0,
  });
}

/**
 * Glimpse tag catalog for the guided Glimpse flow (#2427) — an authored
 * catalog that rarely changes, so a longer staleTime avoids refetching on
 * every CG stage visit.
 */
export function useGlimpseTags(pathId?: number) {
  return useQuery({
    queryKey: characterCreationKeys.glimpseTags(pathId),
    queryFn: () => getGlimpseTags(pathId),
    staleTime: 5 * 60 * 1000,
  });
}

export function useVacancies(draftId: number | undefined, organizationId?: number) {
  return useQuery({
    queryKey: characterCreationKeys.vacancies(draftId ?? 0, organizationId),
    queryFn: () => getVacancies(draftId as number, organizationId),
    enabled: draftId !== undefined,
  });
}

// Perspective entries (CG wizard perspective panels, #3281)
export function useBeginningsPerspectives(beginningId: number | null | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.beginningsPerspectives(beginningId ?? 0),
    queryFn: () => getBeginningsPerspectives(beginningId!),
    enabled: !!beginningId,
    staleTime: 5 * 60 * 1000,
  });
}

export function useTraditionPerspectives(traditionId: number | null | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.traditionPerspectives(traditionId ?? 0),
    queryFn: () => getTraditionPerspectives(traditionId!),
    enabled: !!traditionId,
    staleTime: 5 * 60 * 1000,
  });
}

// =============================================================================
// Build-Your-Own Magic System hooks
// =============================================================================

export function useTechniqueStyles() {
  return useQuery({
    queryKey: characterCreationKeys.techniqueStyles(),
    queryFn: getTechniqueStyles,
  });
}

export function useEffectTypes() {
  return useQuery({
    queryKey: characterCreationKeys.effectTypes(),
    queryFn: getEffectTypes,
  });
}

export function useRestrictions(effectTypeId?: number) {
  return useQuery({
    queryKey: characterCreationKeys.restrictions(effectTypeId),
    queryFn: () => getRestrictions(effectTypeId),
  });
}

export function useConsequencePoolCatalog() {
  return useQuery({
    queryKey: characterCreationKeys.consequencePoolCatalog(),
    queryFn: getConsequencePoolCatalog,
  });
}

export function useCreateGift() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createGift,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.gifts() });
    },
  });
}

export function useCreateTechnique() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createTechnique,
    onSuccess: (data) => {
      queryClient.invalidateQueries({
        queryKey: characterCreationKeys.techniques(data.gift),
      });
    },
  });
}

export function useUpdateTechnique() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      techniqueId,
      data,
    }: {
      techniqueId: number;
      data: Parameters<typeof updateTechnique>[1];
    }) => updateTechnique(techniqueId, data),
    onSuccess: (data) => {
      queryClient.invalidateQueries({
        queryKey: characterCreationKeys.techniques(data.gift),
      });
    },
  });
}

export function useDeleteTechnique() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteTechnique,
    onSuccess: () => {
      // Invalidate all technique queries since we don't know the gift
      queryClient.invalidateQueries({
        queryKey: [...characterCreationKeys.all, 'techniques'],
      });
    },
  });
}

// =============================================================================
// Skills System hooks
// =============================================================================

/**
 * Get all skills with their specializations.
 */
export function useSkills() {
  return useQuery({
    queryKey: characterCreationKeys.skills(),
    queryFn: getSkillsWithSpecializations,
  });
}

/**
 * Get skill point budget configuration.
 */
export function useSkillPointBudget() {
  return useQuery({
    queryKey: characterCreationKeys.skillBudget(),
    queryFn: getSkillPointBudget,
  });
}

/**
 * Get skill suggestions for a specific path.
 */
export function usePathSkillSuggestions(pathId: number | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.pathSkillSuggestions(pathId!),
    queryFn: () => getPathSkillSuggestions(pathId!),
    enabled: !!pathId,
  });
}

// =============================================================================
// Facet Hooks
// =============================================================================

export function useFacets() {
  return useQuery({
    queryKey: characterCreationKeys.facets(),
    queryFn: getFacets,
  });
}

/** What a typed spelling is near, asked only while a picker needs it (#4197). */
export function useNearFacets(name: string, enabled: boolean) {
  return useQuery({
    queryKey: [...characterCreationKeys.facets(), 'near', name] as const,
    queryFn: () => getNearFacets(name),
    enabled,
    staleTime: 30_000,
  });
}

/** Staff create a facet from a picker; the vocabulary refetches so every picker sees it. */
export function useCreateFacet() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createFacet,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.facets() }).catch(() => {});
    },
  });
}

// =============================================================================
// Tarot Card Hooks
// =============================================================================

export function useTarotCards() {
  return useQuery({
    queryKey: characterCreationKeys.tarotCards(),
    queryFn: getTarotCards,
  });
}

export function useNamingRitualConfig() {
  return useQuery({
    queryKey: characterCreationKeys.namingRitualConfig(),
    queryFn: getNamingRitualConfig,
  });
}

// =============================================================================
// Traditions Hooks
// =============================================================================

export function useTraditions(beginningId: number | undefined, pathId?: number) {
  return useQuery({
    queryKey: characterCreationKeys.traditions(beginningId!, pathId),
    queryFn: () => getTraditions(beginningId!, pathId),
    enabled: !!beginningId,
  });
}

export function useSelectTradition() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ draftId, traditionId }: { draftId: number; traditionId: number | null }) =>
      selectTradition(draftId, traditionId),
    onSuccess: (_data, { draftId }) => {
      // Invalidate draft since tradition affects magic validation
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.draft() });
      // Selecting a tradition may auto-add a required distinction, affecting CG points
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.draftCGPoints(draftId) });
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.waitingSheet(draftId) });
      // The Tradition opens its own schooling and carries its own drawback; the draft let go
      // of the last one's.
      queryClient.invalidateQueries({ queryKey: heldCardsKey(draftId) });
      queryClient.invalidateQueries({ queryKey: draftOffersPrefix(draftId) });
      // The gift (and downstream technique) catalog is scoped per-tradition — refetch
      // immediately so GiftSelector's stale-pick reset (and the funnel UI generally)
      // sees the new tradition's options right away instead of on the next unrelated
      // refetch. Invalidate the technique-options key by its draftId-scoped prefix
      // (no giftId yet known here) so every cached (draftId, giftId) entry is covered.
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.cgGifts(draftId) });
      queryClient.invalidateQueries({
        queryKey: [...characterCreationKeys.all, 'cg-technique-options', draftId],
      });
    },
  });
}

// =============================================================================
// Application Hooks
// =============================================================================

export function useDraftApplication(draftId: number | undefined) {
  return useQuery({
    queryKey: characterCreationKeys.application(draftId!),
    queryFn: () => getDraftApplication(draftId!),
    enabled: !!draftId,
    // Staff answer from their own browser, and the stages stay read-only until this says so
    // (#5773): asked again whenever the player comes back to the page, and while they wait on it.
    staleTime: 0,
    refetchInterval: ({ state }) =>
      state.data?.status === 'submitted' || state.data?.status === 'in_review' ? 30_000 : false,
  });
}

export function useUnsubmitDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (draftId: number) => unsubmitDraft(draftId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.all });
    },
  });
}

export function useResubmitDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ draftId, comment }: { draftId: number; comment?: string }) =>
      resubmitDraft(draftId, comment),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.all });
    },
  });
}

export function useWithdrawDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (draftId: number) => withdrawDraft(draftId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: characterCreationKeys.all });
    },
  });
}

export function useAddDraftComment() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ draftId, text }: { draftId: number; text: string }) =>
      addDraftComment(draftId, text),
    onSuccess: (_data, { draftId }) => {
      queryClient.invalidateQueries({
        queryKey: characterCreationKeys.application(draftId),
      });
    },
  });
}

// ---------------------------------------------------------------------------
// House creator (#1884 Phase D)
// ---------------------------------------------------------------------------

export function useClaimableTitles() {
  return useQuery({
    queryKey: ['character-creation', 'house-titles'],
    queryFn: getClaimableTitles,
  });
}

export function useHouseClaim(draftId: number | undefined) {
  return useQuery({
    queryKey: ['character-creation', 'house-claim', draftId],
    queryFn: () => getHouseClaim(draftId!),
    enabled: draftId !== undefined,
  });
}
