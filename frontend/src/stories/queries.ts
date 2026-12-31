/**
 * Stories React Query hooks
 *
 * Wraps every api.ts function with React Query hooks.
 * storiesKeys factory provides consistent query keys for cache invalidation.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import * as api from './api';
import { gmKeys } from '@/gm/queries';
import { tablesKeys } from '@/tables/queries';
import type {
  CreateBeatScenarioBody,
  ListBeatsParams,
  ListChaptersParams,
  ListClaimsParams,
  ListContributionsParams,
  ListCustodyClearancesParams,
  ListErasParams,
  ListEpisodesParams,
  ListGMProfilesParams,
  ListGroupProgressParams,
  ListProgressionRequirementsParams,
  ListProtectedSubjectsParams,
  ListSessionRequestsParams,
  ListStakeTemplatesParams,
  ListStoryGMOffersParams,
  ListStoriesParams,
  ListTransitionRequiredOutcomesParams,
  ListTransitionsParams,
  SaveTransitionWithOutcomesBody,
  SendStoryOOCBody,
} from './api';
import type {
  ApproveClaimBody,
  AssignStoryBody,
  Beat,
  BeatOutcome,
  CanonReviewChangesBody,
  CanonReviewClearBody,
  ChapterCreateBody,
  ClearanceDecisionBody,
  ClearanceResolveBody,
  ContributeBeatBody,
  CreateEventBody,
  Era,
  EraCreateBody,
  EpisodeCreateBody,
  EpisodeProgressionRequirement,
  MarkBeatBody,
  OfferStoryToGMBody,
  ProtectedSubjectCreateBody,
  ProtectedSubjectUpdateBody,
  PromoteEpisodeBody,
  RejectClaimBody,
  RequestClaimBody,
  RequestClearanceBody,
  RespondToOfferBody,
  ResolveEpisodeBody,
  StakeRequestBody,
  StakeUpdateBody,
  StakeResolutionRequestBody,
  StakeResolutionUpdateBody,
  StakeRewardLineRequestBody,
  StakeRewardLineUpdateBody,
  StoryCreateBody,
  StoryNoteRequest,
  TransitionRequiredOutcome,
} from './types';

export type { BeatOutcome };

// ---------------------------------------------------------------------------
// Query key factory
// ---------------------------------------------------------------------------

const storiesAll = ['stories'] as const;

/**
 * Params-eliding list-key builder (2026-07 audit fix). The old shape appended
 * `params` unconditionally, so a no-arg invalidation call produced
 * `['stories','beats',undefined]` — which React Query v5's partial matching
 * does NOT treat as a prefix of `['stories','beats',{episode:5}]`. Every
 * no-arg `storiesKeys.xxx()` invalidation therefore matched nothing the user
 * was looking at. Eliding the slot makes the no-arg form a true prefix.
 */
function listKey<P>(segment: string) {
  return (params?: P) =>
    params === undefined
      ? ([...storiesAll, segment] as const)
      : ([...storiesAll, segment, params] as const);
}

export const storiesKeys = {
  all: storiesAll,

  // Dashboards
  myActive: () => [...storiesKeys.all, 'my-active'] as const,
  gmQueue: () => [...storiesKeys.all, 'gm-queue'] as const,
  staffWorkload: () => [...storiesKeys.all, 'staff-workload'] as const,

  // Stories
  storyList: listKey<ListStoriesParams>('list'),
  /** Every story page: each holds the GM's progress line (#5764). */
  storyPages: () => [...storiesKeys.all, 'story'] as const,
  story: (id: number) => [...storiesKeys.all, 'story', id] as const,

  // Chapters
  chapterList: listKey<ListChaptersParams>('chapters'),
  chapter: (id: number) => [...storiesKeys.all, 'chapter', id] as const,

  // Episodes
  episodeList: listKey<ListEpisodesParams>('episodes'),
  episode: (id: number) => [...storiesKeys.all, 'episode', id] as const,

  // Beats
  beatList: listKey<ListBeatsParams>('beats'),
  beat: (id: number) => [...storiesKeys.all, 'beat', id] as const,
  // #3562 readiness dashboard + open stakes-contract-activation lock
  beatReadiness: (id: number) => [...storiesKeys.all, 'beat', id, 'readiness'] as const,
  beatActivations: (beatId: number) => [...storiesKeys.all, 'beat', beatId, 'activations'] as const,

  // #3562 beat-scoped consequence pool catalog + detail
  consequencePools: () => [...storiesKeys.all, 'consequence-pools', 'beat'] as const,
  consequencePoolDetail: (id: number) => [...storiesKeys.all, 'consequence-pool', id] as const,

  // Progress
  groupProgress: listKey<ListGroupProgressParams>('group-progress'),
  globalProgress: listKey<{ story?: number; is_active?: boolean; page?: number }>(
    'global-progress'
  ),

  // Contributions
  contributions: listKey<ListContributionsParams>('contributions'),

  // AGM Claims
  agmClaims: listKey<ListClaimsParams>('agm-claims'),
  agmClaim: (id: number) => [...storiesKeys.all, 'agm-claim', id] as const,

  // Session requests
  sessionRequests: listKey<ListSessionRequestsParams>('session-requests'),
  sessionRequest: (id: number) => [...storiesKeys.all, 'session-request', id] as const,

  // Story log
  storyLog: (id: number) => [...storiesKeys.all, 'story', id, 'log'] as const,

  // Story notes (OOC authorial memory) — keyed by owning story
  storyNotes: (storyId: number) => [...storiesKeys.all, 'story-notes', storyId] as const,

  // Transitions (Wave 9)
  transitionList: listKey<ListTransitionsParams>('transitions'),
  transition: (id: number) => [...storiesKeys.all, 'transition', id] as const,

  // EpisodeProgressionRequirements (Wave 9)
  progressionRequirements: listKey<ListProgressionRequirementsParams>('progression-requirements'),

  // TransitionRequiredOutcomes (Wave 9)
  transitionRequiredOutcomes: listKey<ListTransitionRequiredOutcomesParams>(
    'transition-required-outcomes'
  ),

  // StoryGMOffers (Wave 5)
  storyGMOffers: listKey<ListStoryGMOffersParams>('story-gm-offers'),
  storyGMOffer: (id: number) => [...storiesKeys.all, 'story-gm-offer', id] as const,

  // GMProfiles (Wave 5)
  gmProfiles: listKey<ListGMProfilesParams>('gm-profiles'),

  // Eras (Wave 6)
  eraList: listKey<ListErasParams>('eras'),
  era: (id: number) => [...storiesKeys.all, 'era', id] as const,

  // StoryProtectedSubject (#2001 Task 8)
  protectedSubjects: listKey<ListProtectedSubjectsParams>('protected-subjects'),

  // CustodyClearance (#2001 Task 8)
  custodyClearances: listKey<ListCustodyClearancesParams>('custody-clearances'),

  // Stakes (#1770, ASSET subject + npc_regard_delta widened #3561). Reuses
  // beatReadiness/beatActivations above (#3562) for the readiness/lock keys -
  // stakes only add the beat-scoped list, the per-stake/per-resolution child
  // lists, the staff-authored template catalog, and the player-safe summary.
  stakes: (beatId: number) => [...storiesKeys.all, 'stakes', beatId] as const,
  stakeResolutions: (stakeId: number) =>
    [...storiesKeys.all, 'stake-resolutions', stakeId] as const,
  stakeRewardLines: (resolutionId: number) =>
    [...storiesKeys.all, 'stake-reward-lines', resolutionId] as const,
  stakeTemplates: listKey<ListStakeTemplatesParams>('stake-templates'),
  stakesSummary: (beatId: number) =>
    [...storiesKeys.all, 'beat', beatId, 'stakes-summary'] as const,
};

// ---------------------------------------------------------------------------
// Dashboard hooks
// ---------------------------------------------------------------------------

/** `optional`: the page shows without this answer, so a failure stays with the caller. */
export function useMyActiveStories({ optional = false }: { optional?: boolean } = {}) {
  return useQuery({
    queryKey: storiesKeys.myActive(),
    queryFn: api.getMyActiveStories,
    throwOnError: !optional,
  });
}

export function useGMQueue() {
  return useQuery({
    queryKey: storiesKeys.gmQueue(),
    queryFn: api.getGMQueue,
    throwOnError: true,
  });
}

export function useStaffWorkload() {
  return useQuery({
    queryKey: storiesKeys.staffWorkload(),
    queryFn: api.getStaffWorkload,
    throwOnError: true,
  });
}

// ---------------------------------------------------------------------------
// Canon review lifecycle (#2003/#3304) — the PENDING list lives on
// StaffWorkloadResponse, so only the two decision mutations are needed here;
// both invalidate staff-workload to refresh the queue.
// ---------------------------------------------------------------------------

export function useClearCanonReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ reviewId, body }: { reviewId: number; body: CanonReviewClearBody }) =>
      api.clearCanonReview(reviewId, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.staffWorkload() }).catch(() => {});
    },
  });
}

export function useRequestCanonReviewChanges() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ reviewId, body }: { reviewId: number; body: CanonReviewChangesBody }) =>
      api.requestCanonReviewChanges(reviewId, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.staffWorkload() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Story hooks
// ---------------------------------------------------------------------------

export function useStoryList(params?: ListStoriesParams) {
  return useQuery({
    queryKey: storiesKeys.storyList(params),
    queryFn: () => api.listStories(params),
    throwOnError: true,
  });
}

/**
 * Browse all stories the current user can see (backend-scoped).
 * Optionally filtered by owner. Used by BrowseStoriesPage.
 */
export function useBrowseStories(owner?: string, page = 1) {
  // 100 is the most the server gives in one page.
  const params: ListStoriesParams = { page, page_size: 100, ...(owner && { owner }) };
  return useQuery({
    queryKey: storiesKeys.storyList(params),
    queryFn: () => api.listStories(params),
    throwOnError: true,
  });
}

export function useStory(id: number) {
  return useQuery({
    queryKey: storiesKeys.story(id),
    queryFn: () => api.getStory(id),
    throwOnError: true,
  });
}

export function useCreateStory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: StoryCreateBody) => api.createStory(data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
    },
  });
}

export function useUpdateStory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<StoryCreateBody> }) =>
      api.updateStory(id, data),
    onSuccess: (_, { id }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.story(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
    },
  });
}

export function useSetStoryNonLethal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, isNonLethal }: { id: number; isNonLethal: boolean }) =>
      api.setStoryNonLethal(id, isNonLethal),
    onSuccess: (_, { id }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.story(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
    },
  });
}

export function useDeleteStory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteStory(id),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      // Invalidate the deleted story's cache; the refetch will 404 and clear it.
      qc.invalidateQueries({ queryKey: storiesKeys.story(id) }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Chapter hooks
// ---------------------------------------------------------------------------

export function useChapterList(params?: ListChaptersParams) {
  return useQuery({
    queryKey: storiesKeys.chapterList(params),
    queryFn: () => api.listChapters(params),
    throwOnError: true,
  });
}

export function useChapter(id: number) {
  return useQuery({
    queryKey: storiesKeys.chapter(id),
    queryFn: () => api.getChapter(id),
    throwOnError: true,
  });
}

export function useCreateChapter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ChapterCreateBody) => api.createChapter(data),
    onSuccess: (_, { story }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.chapterList({ story }) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.story(story) }).catch(() => {});
    },
  });
}

export function useUpdateChapter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<ChapterCreateBody> }) =>
      api.updateChapter(id, data),
    onSuccess: (_, { id }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.chapter(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.chapterList() }).catch(() => {});
    },
  });
}

export function useDeleteChapter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteChapter(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.chapterList() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Episode hooks
// ---------------------------------------------------------------------------

export function useEpisodeList(params?: ListEpisodesParams) {
  return useQuery({
    queryKey: storiesKeys.episodeList(params),
    queryFn: () => api.listEpisodes(params),
    throwOnError: true,
  });
}

/** One episode. Id 0 means "none yet" (a closed edit dialog) and fetches nothing. */
export function useEpisode(id: number) {
  return useQuery({
    queryKey: storiesKeys.episode(id),
    queryFn: () => api.getEpisode(id),
    enabled: id > 0,
    throwOnError: true,
  });
}

export function useCreateEpisode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: EpisodeCreateBody) => api.createEpisode(data),
    onSuccess: (_, { chapter }) => {
      // Every episode list: the branch form reads the story's, not only the chapter's (#5764).
      qc.invalidateQueries({ queryKey: storiesKeys.episodeList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.chapter(chapter) }).catch(() => {});
    },
  });
}

export function useUpdateEpisode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<EpisodeCreateBody> }) =>
      api.updateEpisode(id, data),
    onSuccess: (_, { id }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.episode(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.episodeList() }).catch(() => {});
    },
  });
}

export function useDeleteEpisode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteEpisode(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.episodeList() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Beat hooks
// ---------------------------------------------------------------------------

export function useBeatList(params?: ListBeatsParams) {
  return useQuery({
    queryKey: storiesKeys.beatList(params),
    queryFn: () => api.listBeats(params),
    throwOnError: true,
  });
}

export function useBeat(id: number) {
  return useQuery({
    queryKey: storiesKeys.beat(id),
    queryFn: () => api.getBeat(id),
    throwOnError: true,
  });
}

export function useCreateBeat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Parameters<typeof api.createBeat>[0]) => api.createBeat(data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
    },
  });
}

export function useUpdateBeat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Parameters<typeof api.updateBeat>[1] }) =>
      api.updateBeat(id, data),
    onSuccess: (_, { id }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beat(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
      // A risk/target_level/consequence-pool edit can flip readiness
      // (e.g. clearing a "missing target_level" problem).
      qc.invalidateQueries({ queryKey: storiesKeys.beatReadiness(id) }).catch(() => {});
    },
  });
}

/** #3562 - the beat's GM readiness dashboard, edit mode only. */
export function useBeatReadiness(id: number, enabled: boolean) {
  return useQuery({
    queryKey: storiesKeys.beatReadiness(id),
    queryFn: () => api.getBeatReadiness(id),
    // The answer names other beats and their stakes, which no mutation here refreshes (#6145).
    staleTime: 0,
    enabled: enabled && id > 0,
  });
}

/**
 * #3562 - the beat's open stakes-contract activation, if any (the lock).
 * Returns the raw list (0 or 1 entries in practice - a beat has at most one
 * open activation); callers read `data?.[0]` for the lock state.
 */
export function useOpenBeatActivation(beatId: number, enabled: boolean) {
  return useQuery({
    queryKey: storiesKeys.beatActivations(beatId),
    queryFn: () => api.listOpenBeatActivations(beatId),
    enabled: enabled && beatId > 0,
  });
}

export function useDeleteBeat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteBeat(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Progress hooks
// ---------------------------------------------------------------------------

export function useGroupStoryProgress(params?: ListGroupProgressParams) {
  return useQuery({
    queryKey: storiesKeys.groupProgress(params),
    queryFn: () => api.listGroupStoryProgress(params),
    throwOnError: true,
  });
}

export function useGlobalStoryProgress(params?: {
  story?: number;
  is_active?: boolean;
  page?: number;
}) {
  return useQuery({
    queryKey: storiesKeys.globalProgress(params),
    queryFn: () => api.listGlobalStoryProgress(params),
    throwOnError: true,
  });
}

// ---------------------------------------------------------------------------
// Aggregate beat contribution hooks
// ---------------------------------------------------------------------------

export function useAggregateBeatContributions(params?: ListContributionsParams) {
  return useQuery({
    queryKey: storiesKeys.contributions(params),
    queryFn: () => api.listAggregateBeatContributions(params),
    throwOnError: true,
  });
}

// ---------------------------------------------------------------------------
// AGM claim hooks
// ---------------------------------------------------------------------------

export function useAssistantGMClaims(params?: ListClaimsParams) {
  return useQuery({
    queryKey: storiesKeys.agmClaims(params),
    queryFn: () => api.listAssistantGMClaims(params),
    throwOnError: true,
  });
}

export function useAssistantGMClaim(id: number) {
  return useQuery({
    queryKey: storiesKeys.agmClaim(id),
    queryFn: () => api.getAssistantGMClaim(id),
    throwOnError: true,
  });
}

// ---------------------------------------------------------------------------
// Session request hooks
// ---------------------------------------------------------------------------

export function useSessionRequests(params?: ListSessionRequestsParams) {
  return useQuery({
    queryKey: storiesKeys.sessionRequests(params),
    queryFn: () => api.listSessionRequests(params),
    throwOnError: true,
  });
}

/** Never throws: the card it feeds has words for an answer that did not come (#5764). */
export function useSessionRequest(id: number) {
  return useQuery({
    queryKey: storiesKeys.sessionRequest(id),
    queryFn: () => api.getSessionRequest(id),
    enabled: id > 0,
    throwOnError: false,
  });
}

// ---------------------------------------------------------------------------
// Action mutation hooks
// ---------------------------------------------------------------------------

export function useResolveEpisode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      episodeId,
      storyId: _storyId,
      ...body
    }: { episodeId: number; storyId: number } & ResolveEpisodeBody) =>
      api.resolveEpisode(episodeId, body),
    onSuccess: (_, { episodeId, storyId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.episode(episodeId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.groupProgress() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.globalProgress() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyLog(storyId) }).catch(() => {});
    },
  });
}

export function useStartStory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ episodeId }: { episodeId: number; storyId: number }) =>
      api.startStoryOnEpisode(episodeId),
    onSuccess: (_, { storyId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.story(storyId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
    },
  });
}

export function usePromoteEpisode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      episodeId,
      storyId: _storyId,
      ...body
    }: { episodeId: number; storyId: number } & PromoteEpisodeBody) =>
      api.promoteEpisode(episodeId, body),
    onSuccess: (_, { episodeId, storyId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.episode(episodeId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.episodeList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.story(storyId) }).catch(() => {});
    },
  });
}

export function useMarkBeat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      beatId,
      storyId: _storyId,
      ...body
    }: { beatId: number; storyId: number } & MarkBeatBody) => api.markBeat(beatId, body),
    onSuccess: (_, { beatId, storyId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beat(beatId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyLog(storyId) }).catch(() => {});
    },
  });
}

export function useCreateBeatScenario() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ beatId, ...body }: { beatId: number } & CreateBeatScenarioBody) =>
      api.createBeatScenario(beatId, body),
    onSuccess: (_, { beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.beat(beatId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
    },
  });
}

/** #3562 - the beat-scoped consequence pool catalog for `ConsequencePoolPicker`'s `<select>`. */
export function useBeatConsequencePools() {
  return useQuery({
    queryKey: storiesKeys.consequencePools(),
    queryFn: () => api.listBeatConsequencePools(),
  });
}

/** #3562 - a single pool's resolved entries for `ConsequencePoolPicker`'s preview. */
export function useConsequencePoolDetail(id: number) {
  return useQuery({
    queryKey: storiesKeys.consequencePoolDetail(id),
    queryFn: () => api.getConsequencePoolDetail(id),
    enabled: id > 0,
  });
}

export function useContributeToBeat() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ beatId, ...body }: { beatId: number } & ContributeBeatBody) =>
      api.contributeToBeat(beatId, body),
    onSuccess: (_, { beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.beat(beatId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.contributions() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
    },
  });
}

export function useRequestClaim() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RequestClaimBody) => api.requestClaim(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaims() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useApproveClaim() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ claimId, ...body }: { claimId: number } & ApproveClaimBody) =>
      api.approveClaim(claimId, body),
    onSuccess: (_, { claimId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaim(claimId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaims() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useRejectClaim() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ claimId, ...body }: { claimId: number } & RejectClaimBody) =>
      api.rejectClaim(claimId, body),
    onSuccess: (_, { claimId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaim(claimId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaims() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useCancelClaim() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (claimId: number) => api.cancelClaim(claimId),
    onSuccess: (_, claimId) => {
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaim(claimId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaims() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useCompleteClaim() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (claimId: number) => api.completeClaim(claimId),
    onSuccess: (_, claimId) => {
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaim(claimId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.agmClaims() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useCreateEventFromSessionRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ requestId, ...body }: { requestId: number } & CreateEventBody) =>
      api.createEventFromSessionRequest(requestId, body),
    onSuccess: (_, { requestId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.sessionRequest(requestId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.sessionRequests() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useCancelSessionRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (requestId: number) => api.cancelSessionRequest(requestId),
    onSuccess: (_, requestId) => {
      qc.invalidateQueries({ queryKey: storiesKeys.sessionRequest(requestId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.sessionRequests() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useResolveSessionRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (requestId: number) => api.resolveSessionRequest(requestId),
    onSuccess: (_, requestId) => {
      qc.invalidateQueries({ queryKey: storiesKeys.sessionRequest(requestId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.sessionRequests() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useStoryLog(storyId: number) {
  return useQuery({
    queryKey: storiesKeys.storyLog(storyId),
    queryFn: () => api.getStoryLog(storyId),
    enabled: storyId > 0,
    throwOnError: true,
  });
}

// ---------------------------------------------------------------------------
// Story OOC sender hook (Wave 8)
// ---------------------------------------------------------------------------

export function useSendStoryOOC() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ storyId, ...data }: { storyId: number } & SendStoryOOCBody) =>
      api.sendStoryOOC(storyId, data),
    onSuccess: (_, { storyId }) => {
      // Invalidate narrative messages so the recipient inbox refreshes.
      qc.invalidateQueries({ queryKey: ['narrative'] }).catch(() => {});
      // Invalidate the story log so the sent notice appears there.
      qc.invalidateQueries({ queryKey: storiesKeys.storyLog(storyId) }).catch(() => {});
    },
  });
}

export function useExpireOverdueBeats() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.expireOverdueBeats,
    onSuccess: () => {
      // Expire affects beats across all stories/episodes; invalidate beat lists,
      // dashboards, and workload view. Story/chapter/episode detail queries are
      // left untouched — beat expiry doesn't change episode or story structure.
      qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.staffWorkload() }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// StoryNote hooks (OOC authorial memory)
// ---------------------------------------------------------------------------

export function useStoryNotes(storyId: number) {
  return useQuery({
    queryKey: storiesKeys.storyNotes(storyId),
    queryFn: () => api.listStoryNotes({ story: storyId }),
    enabled: storyId > 0,
    throwOnError: true,
  });
}

export function useCreateStoryNote() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: StoryNoteRequest) => api.createStoryNote(body),
    onSuccess: (_, { story }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyNotes(story) }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// Transition hooks (Wave 9 author editor)
// ---------------------------------------------------------------------------

export function useTransitionList(params?: ListTransitionsParams) {
  return useQuery({
    queryKey: storiesKeys.transitionList(params),
    queryFn: () => api.listTransitions(params),
    throwOnError: true,
  });
}

export function useDeleteTransition() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteTransition(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.transitionList() }).catch(() => {});
    },
  });
}

// Wave 13: atomic save-with-outcomes mutation
export function useSaveTransitionWithOutcomes() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SaveTransitionWithOutcomesBody) => api.saveTransitionWithOutcomes(body),
    onSuccess: (transition) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyPages() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.transitionList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.transition(transition.id) }).catch(() => {});
      // The atomic save replaces the transition's full outcome set — without
      // this, TransitionFormDialog repopulated its routing rows from the stale
      // outcome cache on reopen and a second save silently reverted the edit.
      qc.invalidateQueries({
        queryKey: storiesKeys.transitionRequiredOutcomes(),
      }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// EpisodeProgressionRequirement hooks (Wave 9 author editor)
// ---------------------------------------------------------------------------

export function useProgressionRequirements(params?: ListProgressionRequirementsParams) {
  return useQuery({
    queryKey: storiesKeys.progressionRequirements(params),
    queryFn: () => api.listProgressionRequirements(params),
    enabled: params?.episode !== undefined,
    throwOnError: true,
  });
}

export function useCreateProgressionRequirement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Omit<EpisodeProgressionRequirement, 'id'>) =>
      api.createProgressionRequirement(data),
    onSuccess: (_, { episode }) => {
      qc.invalidateQueries({
        queryKey: storiesKeys.progressionRequirements({ episode }),
      }).catch(() => {});
    },
  });
}

export function useDeleteProgressionRequirement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, episodeId: _episodeId }: { id: number; episodeId: number }) =>
      api.deleteProgressionRequirement(id),
    onSuccess: (_, { episodeId }) => {
      qc.invalidateQueries({
        queryKey: storiesKeys.progressionRequirements({ episode: episodeId }),
      }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// TransitionRequiredOutcome hooks (Wave 9 author editor)
// ---------------------------------------------------------------------------

export function useTransitionRequiredOutcomes(params?: ListTransitionRequiredOutcomesParams) {
  return useQuery({
    queryKey: storiesKeys.transitionRequiredOutcomes(params),
    queryFn: () => api.listTransitionRequiredOutcomes(params),
    enabled: params?.transition !== undefined,
    throwOnError: true,
  });
}

export function useCreateTransitionRequiredOutcome() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Omit<TransitionRequiredOutcome, 'id'>) =>
      api.createTransitionRequiredOutcome(data),
    onSuccess: (_, { transition }) => {
      qc.invalidateQueries({
        queryKey: storiesKeys.transitionRequiredOutcomes({ transition }),
      }).catch(() => {});
    },
  });
}

export function useDeleteTransitionRequiredOutcome() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, transitionId: _transitionId }: { id: number; transitionId: number }) =>
      api.deleteTransitionRequiredOutcome(id),
    onSuccess: (_, { transitionId }) => {
      qc.invalidateQueries({
        queryKey: storiesKeys.transitionRequiredOutcomes({ transition: transitionId }),
      }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// StoryGMOffer hooks (Wave 5)
// ---------------------------------------------------------------------------

export function useStoryGMOffers(params?: ListStoryGMOffersParams) {
  return useQuery({
    queryKey: storiesKeys.storyGMOffers(params),
    queryFn: () => api.listStoryGMOffers(params),
    throwOnError: true,
  });
}

export function useAssignStory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ storyId, ...body }: { storyId: number } & AssignStoryBody) =>
      api.assignStory(storyId, body),
    onSuccess: (_, { storyId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.story(storyId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
    },
  });
}

export function useDetachStoryFromTable() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (storyId: number) => api.detachStoryFromTable(storyId),
    onSuccess: (_, storyId) => {
      // The table's story count and list.
      qc.invalidateQueries({ queryKey: tablesKeys.all }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.story(storyId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.myActive() }).catch(() => {});
    },
  });
}

export function useOfferStoryToGM() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ storyId, ...body }: { storyId: number } & OfferStoryToGMBody) =>
      api.offerStoryToGM(storyId, body),
    onSuccess: (_, { storyId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.story(storyId) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.storyGMOffers() }).catch(() => {});
    },
  });
}

export function useAcceptOffer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ offerId, ...body }: { offerId: number } & RespondToOfferBody) =>
      api.acceptOffer(offerId, body),
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyGMOffers() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.story(updated.story) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.gmQueue() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useDeclineOffer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ offerId, ...body }: { offerId: number } & RespondToOfferBody) =>
      api.declineOffer(offerId, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyGMOffers() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

export function useWithdrawOffer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (offerId: number) => api.withdrawOffer(offerId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.storyGMOffers() }).catch(() => {});
      qc.invalidateQueries({ queryKey: gmKeys.attention }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// GMProfile hooks (Wave 5 — for offer-to-GM picker)
// ---------------------------------------------------------------------------

export function useGMProfiles(params?: ListGMProfilesParams) {
  return useQuery({
    queryKey: storiesKeys.gmProfiles(params),
    queryFn: () => api.listGMProfiles(params),
  });
}

// ---------------------------------------------------------------------------
// Era hooks (Wave 6)
// ---------------------------------------------------------------------------

export function useEras(params?: ListErasParams) {
  return useQuery({
    queryKey: storiesKeys.eraList(params),
    queryFn: () => api.listEras(params),
    throwOnError: true,
  });
}

export function useEra(id: number) {
  return useQuery({
    queryKey: storiesKeys.era(id),
    queryFn: () => api.getEra(id),
    enabled: id > 0,
    throwOnError: true,
  });
}

export function useCreateEra() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: EraCreateBody) => api.createEra(data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.eraList() }).catch(() => {});
    },
  });
}

export function useUpdateEra() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Parameters<typeof api.updateEra>[1] }) =>
      api.updateEra(id, data),
    onSuccess: (_, { id }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.era(id) }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.eraList() }).catch(() => {});
    },
  });
}

export function useDeleteEra() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deleteEra(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: storiesKeys.eraList() }).catch(() => {});
    },
  });
}

export function useAdvanceEra() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.advanceEra(id),
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: storiesKeys.eraList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.era(updated.id) }).catch(() => {});
    },
  });
}

export function useArchiveEra() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.archiveEra(id),
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: storiesKeys.eraList() }).catch(() => {});
      qc.invalidateQueries({ queryKey: storiesKeys.era(updated.id) }).catch(() => {});
    },
  });
}

// ---------------------------------------------------------------------------
// StoryProtectedSubject hooks (#2001 Task 8)
// ---------------------------------------------------------------------------

export function useProtectedSubjects(params?: ListProtectedSubjectsParams) {
  return useQuery({
    queryKey: storiesKeys.protectedSubjects(params),
    queryFn: () => api.listProtectedSubjects(params),
    throwOnError: true,
  });
}

export function useCreateProtectedSubject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ProtectedSubjectCreateBody) => api.createProtectedSubject(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [...storiesKeys.all, 'protected-subjects'] }).catch(
        () => {}
      );
    },
  });
}

export function useUpdateProtectedSubject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: ProtectedSubjectUpdateBody }) =>
      api.updateProtectedSubject(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [...storiesKeys.all, 'protected-subjects'] }).catch(
        () => {}
      );
    },
  });
}

export function useDeactivateProtectedSubject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.deactivateProtectedSubject(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: [...storiesKeys.all, 'protected-subjects'] }).catch(
        () => {}
      );
    },
  });
}

// ---------------------------------------------------------------------------
// CustodyClearance hooks (#2001 Task 8)
// ---------------------------------------------------------------------------

export function useCustodyClearances(params?: ListCustodyClearancesParams) {
  return useQuery({
    queryKey: storiesKeys.custodyClearances(params),
    queryFn: () => api.listCustodyClearances(params),
    throwOnError: true,
  });
}

function invalidateClearances(qc: ReturnType<typeof useQueryClient>) {
  qc.invalidateQueries({ queryKey: [...storiesKeys.all, 'custody-clearances'] }).catch(() => {});
}

export function useRequestClearance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RequestClearanceBody) => api.requestClearance(body),
    onSuccess: () => invalidateClearances(qc),
  });
}

export function useGrantClearance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: ClearanceDecisionBody }) =>
      api.grantClearance(id, body),
    onSuccess: () => invalidateClearances(qc),
  });
}

export function useDenyClearance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: ClearanceDecisionBody }) =>
      api.denyClearance(id, body),
    onSuccess: () => invalidateClearances(qc),
  });
}

export function useEscalateClearance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.escalateClearance(id),
    onSuccess: () => invalidateClearances(qc),
  });
}

export function useResolveClearance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: ClearanceResolveBody }) =>
      api.resolveClearance(id, body),
    onSuccess: () => invalidateClearances(qc),
  });
}

export function useRevokeClearance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.revokeClearance(id),
    onSuccess: () => invalidateClearances(qc),
  });
}

// ---------------------------------------------------------------------------
// Stakes (#1770 pillars 1/2/3/5/7/8; ASSET subject + npc_regard_delta +
// transitions_subject_asset widened #3561). Every mutation's variables carry
// an explicit beatId - StakeResolution keys off `stake`, not `beat`, and
// StakeRewardLine keys off `resolution`, so beatId can't always be read back
// from the write body/response; requiring it uniformly gives Task 7/8 one
// invalidation contract for every stakes mutation, not two.
// ---------------------------------------------------------------------------

/** The beat's authored Stake rows. */
export function useStakes(beatId: number, enabled: boolean) {
  return useQuery({
    queryKey: storiesKeys.stakes(beatId),
    queryFn: () => api.listStakes({ beat: beatId }),
    enabled: enabled && beatId > 0,
  });
}

function invalidateStakeSurfaces(qc: ReturnType<typeof useQueryClient>, beatId: number) {
  qc.invalidateQueries({ queryKey: storiesKeys.stakes(beatId) }).catch(() => {});
  qc.invalidateQueries({ queryKey: storiesKeys.beatReadiness(beatId) }).catch(() => {});
  qc.invalidateQueries({ queryKey: storiesKeys.stakesSummary(beatId) }).catch(() => {});
  // A beat says whether its outcomes are written.
  qc.invalidateQueries({ queryKey: storiesKeys.beatList() }).catch(() => {});
}

export function useCreateStake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ beatId: _beatId, ...body }: { beatId: number } & StakeRequestBody) =>
      api.createStake(body),
    onSuccess: (_, { beatId }) => invalidateStakeSurfaces(qc, beatId),
  });
}

export function useUpdateStake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      beatId: _beatId,
      ...body
    }: { id: number; beatId: number } & StakeUpdateBody) => api.updateStake(id, body),
    onSuccess: (_, { beatId }) => invalidateStakeSurfaces(qc, beatId),
  });
}

export function useDeleteStake() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id }: { id: number; beatId: number }) => api.deleteStake(id),
    onSuccess: (_, { beatId }) => invalidateStakeSurfaces(qc, beatId),
  });
}

/** One stake's authored resolution branches. */
export function useStakeResolutions(stakeId: number, enabled: boolean) {
  return useQuery({
    queryKey: storiesKeys.stakeResolutions(stakeId),
    queryFn: () => api.listStakeResolutions({ stake: stakeId }),
    enabled: enabled && stakeId > 0,
  });
}

export function useCreateStakeResolution() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ beatId: _beatId, ...body }: { beatId: number } & StakeResolutionRequestBody) =>
      api.createStakeResolution(body),
    onSuccess: (created, { beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.stakeResolutions(created.stake) }).catch(
        () => {}
      );
      invalidateStakeSurfaces(qc, beatId);
    },
  });
}

export function useUpdateStakeResolution() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      stakeId: _stakeId,
      beatId: _beatId,
      ...body
    }: {
      id: number;
      stakeId: number;
      beatId: number;
    } & StakeResolutionUpdateBody) => api.updateStakeResolution(id, body),
    onSuccess: (_, { stakeId, beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.stakeResolutions(stakeId) }).catch(() => {});
      invalidateStakeSurfaces(qc, beatId);
    },
  });
}

export function useDeleteStakeResolution() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id }: { id: number; stakeId: number; beatId: number }) =>
      api.deleteStakeResolution(id),
    onSuccess: (_, { stakeId, beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.stakeResolutions(stakeId) }).catch(() => {});
      invalidateStakeSurfaces(qc, beatId);
    },
  });
}

/** One resolution branch's authored win-side reward payouts. */
export function useStakeRewardLines(resolutionId: number, enabled: boolean) {
  return useQuery({
    queryKey: storiesKeys.stakeRewardLines(resolutionId),
    queryFn: () => api.listStakeRewardLines({ resolution: resolutionId }),
    enabled: enabled && resolutionId > 0,
  });
}

export function useCreateStakeRewardLine() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ beatId: _beatId, ...body }: { beatId: number } & StakeRewardLineRequestBody) =>
      api.createStakeRewardLine(body),
    onSuccess: (created, { beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.stakeRewardLines(created.resolution) }).catch(
        () => {}
      );
      invalidateStakeSurfaces(qc, beatId);
    },
  });
}

export function useUpdateStakeRewardLine() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      resolutionId: _resolutionId,
      beatId: _beatId,
      ...body
    }: {
      id: number;
      resolutionId: number;
      beatId: number;
    } & StakeRewardLineUpdateBody) => api.updateStakeRewardLine(id, body),
    onSuccess: (_, { resolutionId, beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.stakeRewardLines(resolutionId) }).catch(
        () => {}
      );
      invalidateStakeSurfaces(qc, beatId);
    },
  });
}

export function useDeleteStakeRewardLine() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id }: { id: number; resolutionId: number; beatId: number }) =>
      api.deleteStakeRewardLine(id),
    onSuccess: (_, { resolutionId, beatId }) => {
      qc.invalidateQueries({ queryKey: storiesKeys.stakeRewardLines(resolutionId) }).catch(
        () => {}
      );
      invalidateStakeSurfaces(qc, beatId);
    },
  });
}

/** The staff-authored stake catalog (read-only here; templates aren't written from this editor). */
export function useStakeTemplates(params?: ListStakeTemplatesParams) {
  return useQuery({
    queryKey: storiesKeys.stakeTemplates(params),
    queryFn: () => api.listStakeTemplates(params),
  });
}

/** The beat's player-safe stakes summary (`GET /api/beats/{id}/stakes-summary/`). */
export function useStakesSummary(beatId: number, enabled: boolean) {
  return useQuery({
    queryKey: storiesKeys.stakesSummary(beatId),
    queryFn: () => api.getStakesSummary(beatId),
    enabled: enabled && beatId > 0,
  });
}

// Suppress unused-import lint - Beat is re-exported for consumers
export type { Beat, Era };
