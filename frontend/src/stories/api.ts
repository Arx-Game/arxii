/**
 * Stories API functions
 *
 * Covers the full Phase 1-3 backend surface:
 * - Story / Chapter / Episode / Beat CRUD
 * - Progress models (GROUP / GLOBAL; CHARACTER owner has no ViewSet)
 * - Action endpoints (resolve, mark, contribute, AGM claims, session requests)
 * - Dashboards (my-active, gm-queue, staff-workload)
 *
 * NOTE: /api/stories/{id}/log/ is intentionally omitted — the backend
 * endpoint does not exist yet. A backend action endpoint must be added
 * before Wave 3 can land the log reader UI.
 *
 * Uses apiFetch from @/evennia_replacements/api.
 */

import { apiFetch } from '@/evennia_replacements/api';
import type { EntitySearchResult } from '@/components/EntitySearchField';
import { searchEntries as searchCodexEntriesApi } from '@/codex/api';
import { throwApiError } from '@/lib/errors';
import type { MissionTemplate } from '@/missions/types';
import type { components } from '@/generated/api';
import type {
  AggregateBeatContribution,
  ApproveClaimBody,
  AssignStoryBody,
  AssistantGMClaim,
  Beat,
  BeatCompletion,
  BeatCreateBody,
  BeatReadiness,
  BeatUpdateBody,
  CanonReview,
  CanonReviewChangesBody,
  CanonReviewClearBody,
  Chapter,
  ChapterCreateBody,
  ChapterList,
  ClearanceDecisionBody,
  ClearanceResolveBody,
  ConsequencePoolCatalog,
  ConsequencePoolDetail,
  ContributeBeatBody,
  CreateEventBody,
  CustodyClearance,
  Era,
  EraCreateBody,
  Episode,
  EpisodeCreateBody,
  EpisodeList,
  EpisodeProgressionRequirement,
  EpisodeResolution,
  GlobalStoryProgress,
  GMProfile,
  GMQueueResponse,
  GroupStoryProgress,
  MarkBeatBody,
  MyActiveStoriesResponse,
  OfferStoryToGMBody,
  PaginatedCustodyClearanceList,
  PaginatedProtectedSubjectList,
  PaginatedResponse,
  ProtectedSubject,
  ProtectedSubjectCreateBody,
  ProtectedSubjectUpdateBody,
  PromoteEpisodeBody,
  RejectClaimBody,
  RequestClaimBody,
  RequestClearanceBody,
  RespondToOfferBody,
  ResolveEpisodeBody,
  SessionRequest,
  StaffWorkloadResponse,
  Stake,
  StakeContractActivation,
  StakeRequestBody,
  StakeResolution,
  StakeResolutionRequestBody,
  StakeResolutionUpdateBody,
  StakeRewardLine,
  StakeRewardLineRequestBody,
  StakeRewardLineUpdateBody,
  StakeUpdateBody,
  StakesSummary,
  PaginatedStakeList,
  PaginatedStakeResolutionList,
  PaginatedStakeRewardLineList,
  PaginatedStakeTemplateList,
  Story,
  StoryCreateBody,
  StoryGMOffer,
  StoryList,
  StoryLogResponse,
  StoryNote,
  StoryNoteRequest,
  Transition,
  TransitionRequiredOutcome,
} from './types';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function jsonHeaders(): HeadersInit {
  return { 'Content-Type': 'application/json' };
}

function buildQueryString(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : '';
}

// ---------------------------------------------------------------------------
// Dashboard endpoints (APIViews — not paginated)
// ---------------------------------------------------------------------------

export async function getMyActiveStories(): Promise<MyActiveStoriesResponse> {
  const res = await apiFetch('/api/stories/my-active/');
  if (!res.ok) throw new Error('Failed to load active stories');
  return res.json() as Promise<MyActiveStoriesResponse>;
}

export async function getGMQueue(): Promise<GMQueueResponse> {
  const res = await apiFetch('/api/stories/gm-queue/');
  if (!res.ok) {
    const err = new Error('Failed to load GM queue') as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json() as Promise<GMQueueResponse>;
}

export async function getStaffWorkload(): Promise<StaffWorkloadResponse> {
  const res = await apiFetch('/api/stories/staff-workload/');
  if (!res.ok) throw new Error('Failed to load staff workload');
  return res.json() as Promise<StaffWorkloadResponse>;
}

// ---------------------------------------------------------------------------
// Canon review lifecycle (#2003/#3304) — staff-only.
//
// The PENDING list itself is not fetched separately: StaffWorkloadResponse
// already carries it (`pending_canon_reviews`), so the panel reuses that
// query instead of duplicating a list call against /api/canon-reviews/.
// ---------------------------------------------------------------------------

/** POST /api/canon-reviews/{id}/clear/ — staff approves a PENDING review. */
export async function clearCanonReview(
  reviewId: number,
  body: CanonReviewClearBody
): Promise<CanonReview> {
  const res = await apiFetch(`/api/canon-reviews/${reviewId}/clear/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = new Error('Failed to clear canon review') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CanonReview>;
}

/** POST /api/canon-reviews/{id}/changes/ — staff sends a PENDING review back with notes. */
export async function requestCanonReviewChanges(
  reviewId: number,
  body: CanonReviewChangesBody
): Promise<CanonReview> {
  const res = await apiFetch(`/api/canon-reviews/${reviewId}/changes/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = new Error('Failed to request changes') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CanonReview>;
}

// ---------------------------------------------------------------------------
// Story reads and CRUD
// ---------------------------------------------------------------------------

export interface ListStoriesParams {
  status?: string;
  owner?: string;
  privacy?: string;
  search?: string;
  ordering?: string;
  primary_table?: number;
  page?: number;
  page_size?: number;
}

export async function listStories(
  params?: ListStoriesParams
): Promise<PaginatedResponse<StoryList>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/stories/${qs}`);
  if (!res.ok) throw new Error('Failed to load stories');
  return res.json() as Promise<PaginatedResponse<StoryList>>;
}

export async function getStory(id: number): Promise<Story> {
  const res = await apiFetch(`/api/stories/${id}/`);
  if (!res.ok) throw new Error(`Failed to load story ${id}`);
  return res.json() as Promise<Story>;
}

export async function createStory(data: StoryCreateBody): Promise<Story> {
  const res = await apiFetch('/api/stories/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Failed to create story');
  return res.json() as Promise<Story>;
}

export async function updateStory(id: number, data: Partial<StoryCreateBody>): Promise<Story> {
  const res = await apiFetch(`/api/stories/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(`Failed to update story ${id}`);
  return res.json() as Promise<Story>;
}

export async function deleteStory(id: number): Promise<void> {
  const res = await apiFetch(`/api/stories/${id}/`, { method: 'DELETE' });
  if (!res.ok) throw new Error(`Failed to delete story ${id}`);
}

// ---------------------------------------------------------------------------
// Chapter reads and CRUD
// ---------------------------------------------------------------------------

export interface ListChaptersParams {
  story?: number;
  is_active?: boolean;
  ordering?: string;
  page?: number;
  page_size?: number;
}

export async function listChapters(
  params?: ListChaptersParams
): Promise<PaginatedResponse<ChapterList>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/chapters/${qs}`);
  if (!res.ok) throw new Error('Failed to load chapters');
  return res.json() as Promise<PaginatedResponse<ChapterList>>;
}

export async function getChapter(id: number): Promise<Chapter> {
  const res = await apiFetch(`/api/chapters/${id}/`);
  if (!res.ok) throw new Error(`Failed to load chapter ${id}`);
  return res.json() as Promise<Chapter>;
}

export async function createChapter(data: ChapterCreateBody): Promise<Chapter> {
  const res = await apiFetch('/api/chapters/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) await throwApiError(res, 'Failed to create chapter');
  return res.json() as Promise<Chapter>;
}

export async function updateChapter(
  id: number,
  data: Partial<ChapterCreateBody>
): Promise<Chapter> {
  const res = await apiFetch(`/api/chapters/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) await throwApiError(res, `Failed to update chapter ${id}`);
  return res.json() as Promise<Chapter>;
}

export async function deleteChapter(id: number): Promise<void> {
  const res = await apiFetch(`/api/chapters/${id}/`, { method: 'DELETE' });
  if (!res.ok) await throwApiError(res, 'Failed to delete chapter');
}

// ---------------------------------------------------------------------------
// Episode reads and CRUD
// ---------------------------------------------------------------------------

export interface ListEpisodesParams {
  chapter?: number;
  story?: number;
  ordering?: string;
  page?: number;
  page_size?: number;
}

export async function listEpisodes(
  params?: ListEpisodesParams
): Promise<PaginatedResponse<EpisodeList>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/episodes/${qs}`);
  if (!res.ok) throw new Error('Failed to load episodes');
  return res.json() as Promise<PaginatedResponse<EpisodeList>>;
}

export async function getEpisode(id: number): Promise<Episode> {
  const res = await apiFetch(`/api/episodes/${id}/`);
  if (!res.ok) throw new Error(`Failed to load episode ${id}`);
  return res.json() as Promise<Episode>;
}

export async function createEpisode(data: EpisodeCreateBody): Promise<Episode> {
  const res = await apiFetch('/api/episodes/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) await throwApiError(res, 'Failed to create episode');
  return res.json() as Promise<Episode>;
}

export async function updateEpisode(
  id: number,
  data: Partial<EpisodeCreateBody>
): Promise<Episode> {
  const res = await apiFetch(`/api/episodes/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) await throwApiError(res, `Failed to update episode ${id}`);
  return res.json() as Promise<Episode>;
}

export async function deleteEpisode(id: number): Promise<void> {
  const res = await apiFetch(`/api/episodes/${id}/`, { method: 'DELETE' });
  if (!res.ok) await throwApiError(res, 'Failed to delete episode');
}

// ---------------------------------------------------------------------------
// Beat reads and CRUD
// ---------------------------------------------------------------------------

export interface ListBeatsParams {
  episode?: number;
  story?: number;
  agm_eligible?: boolean;
  ordering?: string;
  page?: number;
  page_size?: number;
}

export async function listBeats(params?: ListBeatsParams): Promise<PaginatedResponse<Beat>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/beats/${qs}`);
  if (!res.ok) throw new Error('Failed to load beats');
  return res.json() as Promise<PaginatedResponse<Beat>>;
}

export async function getBeat(id: number): Promise<Beat> {
  const res = await apiFetch(`/api/beats/${id}/`);
  if (!res.ok) throw new Error(`Failed to load beat ${id}`);
  return res.json() as Promise<Beat>;
}

export async function createBeat(data: BeatCreateBody): Promise<Beat> {
  const res = await apiFetch('/api/beats/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Failed to create beat');
  return res.json() as Promise<Beat>;
}

export async function updateBeat(id: number, data: BeatUpdateBody): Promise<Beat> {
  const res = await apiFetch(`/api/beats/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(`Failed to update beat ${id}`);
  return res.json() as Promise<Beat>;
}

export async function deleteBeat(id: number): Promise<void> {
  const res = await apiFetch(`/api/beats/${id}/`, { method: 'DELETE' });
  if (!res.ok) await throwApiError(res, 'Failed to delete beat');
}

export interface CreateBeatScenarioBody {
  name: string;
  summary: string;
  risk_tier: number;
}

/**
 * POST /api/beats/{id}/scenario/
 * Returns 201 MissionTemplate on create, 200 when the beat already has one.
 * 400 on `required_mission` (the beat uses a catalog mission, not a
 * bespoke scenario) or `name` (taken).
 */
export async function createBeatScenario(
  beatId: number,
  body: CreateBeatScenarioBody
): Promise<MissionTemplate> {
  const res = await apiFetch(`/api/beats/${beatId}/scenario/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, `Failed to create scenario for beat ${beatId}`);
  return res.json() as Promise<MissionTemplate>;
}

/**
 * GET /api/beats/{id}/readiness/ (#3562) - the GM readiness dashboard for
 * this beat (Lead GM or staff only). Drives `BeatFormDialog`'s readiness
 * strip in edit mode.
 */
export async function getBeatReadiness(id: number): Promise<BeatReadiness> {
  const res = await apiFetch(`/api/beats/${id}/readiness/`);
  if (!res.ok) await throwApiError(res, `Failed to load readiness for beat ${id}`);
  return res.json() as Promise<BeatReadiness>;
}

/**
 * GET /api/stake-activations/?beat=&resolved_at_isnull=true (#3562) - the
 * beat's open stakes-contract activations, if any. A non-empty result means
 * the beat's stakes contract (risk / target_level / consequence pools) is
 * locked: `PATCH /api/beats/{id}/` rejects changes to those fields while an
 * activation is open. Returns the flattened `results` list, not the raw
 * paginated envelope - callers only ever want "is there an open one."
 */
export async function listOpenBeatActivations(beatId: number): Promise<StakeContractActivation[]> {
  const res = await apiFetch(`/api/stake-activations/?beat=${beatId}&resolved_at_isnull=true`);
  if (!res.ok) await throwApiError(res, `Failed to load open activations for beat ${beatId}`);
  const data = (await res.json()) as PaginatedResponse<StakeContractActivation>;
  return data.results;
}

/**
 * GET /api/magic/consequence-pool-catalog/?scope=beat (#3562) - every
 * ConsequencePool a beat's success/failure/expired outcome may fire,
 * widened from the technique-scoped catalog `character-creation/api.ts`'s
 * `getConsequencePoolCatalog` reads (which only sees children of the two
 * technique base pools). Feeds `ConsequencePoolPicker`'s `<select>`.
 */
export async function listBeatConsequencePools(): Promise<ConsequencePoolCatalog[]> {
  const res = await apiFetch('/api/magic/consequence-pool-catalog/?scope=beat');
  if (!res.ok) await throwApiError(res, 'Failed to load consequence pools');
  return res.json() as Promise<ConsequencePoolCatalog[]>;
}

/**
 * GET /api/magic/consequence-pool-catalog/{id}/ (#3562) - a single pool's
 * resolved entries (parent inheritance plus the pool's own entries), the
 * preview `ConsequencePoolPicker` renders under its `<select>`.
 */
export async function getConsequencePoolDetail(id: number): Promise<ConsequencePoolDetail> {
  const res = await apiFetch(`/api/magic/consequence-pool-catalog/${id}/`);
  if (!res.ok) await throwApiError(res, `Failed to load consequence pool ${id}`);
  return res.json() as Promise<ConsequencePoolDetail>;
}

// ---------------------------------------------------------------------------
// Progress reads (GROUP and GLOBAL; CHARACTER owner has no ViewSet)
// ---------------------------------------------------------------------------

export interface ListGroupProgressParams {
  story?: number;
  gm_table?: number;
  is_active?: boolean;
  page?: number;
  page_size?: number;
}

export async function listGroupStoryProgress(
  params?: ListGroupProgressParams
): Promise<PaginatedResponse<GroupStoryProgress>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/group-story-progress/${qs}`);
  if (!res.ok) throw new Error('Failed to load group story progress');
  return res.json() as Promise<PaginatedResponse<GroupStoryProgress>>;
}

export async function listGlobalStoryProgress(params?: {
  story?: number;
  is_active?: boolean;
  page?: number;
  page_size?: number;
}): Promise<PaginatedResponse<GlobalStoryProgress>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/global-story-progress/${qs}`);
  if (!res.ok) throw new Error('Failed to load global story progress');
  return res.json() as Promise<PaginatedResponse<GlobalStoryProgress>>;
}

// ---------------------------------------------------------------------------
// Aggregate beat contributions
// ---------------------------------------------------------------------------

export interface ListContributionsParams {
  beat?: number;
  character_sheet?: number;
  page?: number;
  page_size?: number;
}

export async function listAggregateBeatContributions(
  params?: ListContributionsParams
): Promise<PaginatedResponse<AggregateBeatContribution>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/aggregate-beat-contributions/${qs}`);
  if (!res.ok) throw new Error('Failed to load beat contributions');
  return res.json() as Promise<PaginatedResponse<AggregateBeatContribution>>;
}

// ---------------------------------------------------------------------------
// Assistant GM claims
// ---------------------------------------------------------------------------

export interface ListClaimsParams {
  status?: string;
  beat?: number;
  assistant_gm?: number;
  episode?: number;
  story?: number;
  page?: number;
  page_size?: number;
}

export async function listAssistantGMClaims(
  params?: ListClaimsParams
): Promise<PaginatedResponse<AssistantGMClaim>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/assistant-gm-claims/${qs}`);
  if (!res.ok) throw new Error('Failed to load AGM claims');
  return res.json() as Promise<PaginatedResponse<AssistantGMClaim>>;
}

export async function getAssistantGMClaim(id: number): Promise<AssistantGMClaim> {
  const res = await apiFetch(`/api/assistant-gm-claims/${id}/`);
  if (!res.ok) throw new Error(`Failed to load AGM claim ${id}`);
  return res.json() as Promise<AssistantGMClaim>;
}

// ---------------------------------------------------------------------------
// Session requests
// ---------------------------------------------------------------------------

export interface ListSessionRequestsParams {
  status?: string;
  assigned_gm?: number;
  episode?: number;
  page?: number;
  page_size?: number;
}

export async function listSessionRequests(
  params?: ListSessionRequestsParams
): Promise<PaginatedResponse<SessionRequest>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/session-requests/${qs}`);
  if (!res.ok) throw new Error('Failed to load session requests');
  return res.json() as Promise<PaginatedResponse<SessionRequest>>;
}

export async function getSessionRequest(id: number): Promise<SessionRequest> {
  const res = await apiFetch(`/api/session-requests/${id}/`);
  if (!res.ok) throw new Error(`Failed to load session request ${id}`);
  return res.json() as Promise<SessionRequest>;
}

// ---------------------------------------------------------------------------
// Action endpoints
// ---------------------------------------------------------------------------

/**
 * POST /api/episodes/{id}/resolve/
 * Returns 201 EpisodeResolution on success.
 */
export async function resolveEpisode(
  episodeId: number,
  body: ResolveEpisodeBody
): Promise<EpisodeResolution> {
  const res = await apiFetch(`/api/episodes/${episodeId}/resolve/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // The response carries the server's sentence, which EpisodeReadyCard shows.
    const err = new Error('Failed to resolve episode') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<EpisodeResolution>;
}

/** POST /api/stories/{id}/set-non-lethal/: the Lead GM or staff say whether it can kill. */
export async function setStoryNonLethal(id: number, isNonLethal: boolean): Promise<Story> {
  const res = await apiFetch(`/api/stories/${id}/set-non-lethal/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({ is_non_lethal: isNonLethal }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to change the story');
  return res.json() as Promise<Story>;
}

/**
 * POST /api/episodes/{id}/start/
 * Places a story that stands on no episode on this one (Lead GM or staff, #5764).
 * Returns 200 with the Episode.
 */
export async function startStoryOnEpisode(episodeId: number): Promise<Episode> {
  const res = await apiFetch(`/api/episodes/${episodeId}/start/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) await throwApiError(res, 'Failed to start the story');
  return res.json() as Promise<Episode>;
}

/**
 * POST /api/episodes/{id}/promote/
 * Body: { target: "pitch" | "outline" | "plot" } (a MaturityEnum value).
 * Returns 200 with the updated Episode (EpisodeDetail shape).
 */
export async function promoteEpisode(
  episodeId: number,
  body: PromoteEpisodeBody
): Promise<Episode> {
  const res = await apiFetch(`/api/episodes/${episodeId}/promote/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // Preserve the response for the caller to inspect field errors
    // (PromoteMaturityButton surfaces the MaturityPromotionError message).
    const err = new Error('Failed to promote episode') as Error & {
      response?: Response;
    };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<Episode>;
}

/**
 * POST /api/beats/{id}/mark/
 * Returns 201 BeatCompletion on success.
 */
export async function markBeat(beatId: number, body: MarkBeatBody): Promise<BeatCompletion> {
  const res = await apiFetch(`/api/beats/${beatId}/mark/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // Preserve the response so MarkBeatDialog.onError can surface DRF
    // field errors via `'response' in err` then `response.json()`.
    const err = new Error('Failed to mark beat') as Error & {
      response?: Response;
    };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<BeatCompletion>;
}

/**
 * POST /api/beats/{id}/contribute/
 * Returns 201 AggregateBeatContribution on success.
 */
export async function contributeToBeat(
  beatId: number,
  body: ContributeBeatBody
): Promise<AggregateBeatContribution> {
  const res = await apiFetch(`/api/beats/${beatId}/contribute/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error('Failed to contribute to beat');
  return res.json() as Promise<AggregateBeatContribution>;
}

/**
 * POST /api/assistant-gm-claims/request/
 * Returns 201 AssistantGMClaim on success.
 */
export async function requestClaim(body: RequestClaimBody): Promise<AssistantGMClaim> {
  const res = await apiFetch('/api/assistant-gm-claims/request/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error('Failed to request AGM claim');
  return res.json() as Promise<AssistantGMClaim>;
}

/**
 * POST /api/assistant-gm-claims/{id}/approve/
 * Returns 200 updated AssistantGMClaim on success.
 */
export async function approveClaim(
  claimId: number,
  body?: ApproveClaimBody
): Promise<AssistantGMClaim> {
  const res = await apiFetch(`/api/assistant-gm-claims/${claimId}/approve/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body ?? {}),
  });
  if (!res.ok) throw new Error('Failed to approve AGM claim');
  return res.json() as Promise<AssistantGMClaim>;
}

/**
 * POST /api/assistant-gm-claims/{id}/reject/
 * Returns 200 updated AssistantGMClaim on success.
 */
export async function rejectClaim(
  claimId: number,
  body?: RejectClaimBody
): Promise<AssistantGMClaim> {
  const res = await apiFetch(`/api/assistant-gm-claims/${claimId}/reject/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body ?? {}),
  });
  if (!res.ok) throw new Error('Failed to reject AGM claim');
  return res.json() as Promise<AssistantGMClaim>;
}

/**
 * POST /api/assistant-gm-claims/{id}/cancel/
 * Returns 200 updated AssistantGMClaim on success.
 */
export async function cancelClaim(claimId: number): Promise<AssistantGMClaim> {
  const res = await apiFetch(`/api/assistant-gm-claims/${claimId}/cancel/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error('Failed to cancel AGM claim');
  return res.json() as Promise<AssistantGMClaim>;
}

/**
 * POST /api/assistant-gm-claims/{id}/complete/
 * Returns 200 updated AssistantGMClaim on success.
 */
export async function completeClaim(claimId: number): Promise<AssistantGMClaim> {
  const res = await apiFetch(`/api/assistant-gm-claims/${claimId}/complete/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error('Failed to complete AGM claim');
  return res.json() as Promise<AssistantGMClaim>;
}

/**
 * POST /api/session-requests/{id}/create-event/
 * Returns 201 updated SessionRequest on success (with event FK populated).
 */
export async function createEventFromSessionRequest(
  requestId: number,
  body: CreateEventBody
): Promise<SessionRequest> {
  const res = await apiFetch(`/api/session-requests/${requestId}/create-event/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to create event from session request');
  return res.json() as Promise<SessionRequest>;
}

/**
 * POST /api/session-requests/{id}/cancel/
 * Returns 200 updated SessionRequest on success.
 */
export async function cancelSessionRequest(requestId: number): Promise<SessionRequest> {
  const res = await apiFetch(`/api/session-requests/${requestId}/cancel/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error('Failed to cancel session request');
  return res.json() as Promise<SessionRequest>;
}

/**
 * POST /api/session-requests/{id}/resolve/
 * Returns 200 updated SessionRequest on success.
 */
export async function resolveSessionRequest(requestId: number): Promise<SessionRequest> {
  const res = await apiFetch(`/api/session-requests/${requestId}/resolve/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error('Failed to resolve session request');
  return res.json() as Promise<SessionRequest>;
}

/**
 * GET /api/stories/{id}/log/
 * Returns visibility-filtered story log entries.
 * The generated type for this endpoint is incorrect (shows StoryDetail);
 * the actual response is { entries: StoryLogEntry[] }.
 */
export async function getStoryLog(storyId: number): Promise<StoryLogResponse> {
  const res = await apiFetch(`/api/stories/${storyId}/log/`);
  if (!res.ok) throw new Error('Failed to load story log');
  return res.json() as Promise<StoryLogResponse>;
}

// ---------------------------------------------------------------------------
// Transitions CRUD (Wave 9 author editor)
// ---------------------------------------------------------------------------

export interface ListTransitionsParams {
  source_episode?: number;
  story?: number;
  page?: number;
  page_size?: number;
}

export async function listTransitions(
  params?: ListTransitionsParams
): Promise<PaginatedResponse<Transition>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/transitions/${qs}`);
  if (!res.ok) throw new Error('Failed to load transitions');
  return res.json() as Promise<PaginatedResponse<Transition>>;
}

export async function getTransition(id: number): Promise<Transition> {
  const res = await apiFetch(`/api/transitions/${id}/`);
  if (!res.ok) throw new Error(`Failed to load transition ${id}`);
  return res.json() as Promise<Transition>;
}

export async function deleteTransition(id: number): Promise<void> {
  const res = await apiFetch(`/api/transitions/${id}/`, { method: 'DELETE' });
  if (!res.ok) throw new Error(`Failed to delete transition ${id}`);
}

// ---------------------------------------------------------------------------
// Wave 13: Atomic save-with-outcomes (replaces multi-roundtrip create)
// ---------------------------------------------------------------------------

export interface OutcomeInputBody {
  beat: number;
  /** Beat-level rows only; blank/omitted on stake-level rows (#1770 PR2). */
  required_outcome?: string;
  /**
   * Beat-level rows only (#3565): the scenario option key this row routes
   * on, e.g. "negotiate". Blank/omitted = any option.
   */
  required_outcome_key?: string;
  /** Stake-level routing (#1770 PR2): route on the stake's StakeOutcome column. */
  stake?: number;
  required_stake_column?: string;
}

export interface SaveTransitionWithOutcomesBody {
  source_episode: number;
  target_episode: number | null;
  connection_type: string;
  connection_summary: string;
  order: number;
  outcomes: OutcomeInputBody[];
  /** Omit or pass null for create; pass the existing Transition PK for update. */
  existing_id?: number | null;
}

export async function saveTransitionWithOutcomes(
  body: SaveTransitionWithOutcomesBody
): Promise<Transition> {
  const res = await apiFetch('/api/transitions/save-with-outcomes/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // Preserve the response for the caller to inspect field errors.
    const err = new Error('Failed to save transition with outcomes') as Error & {
      response?: Response;
    };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<Transition>;
}

// ---------------------------------------------------------------------------
// EpisodeProgressionRequirement CRUD (Wave 9 author editor)
// ---------------------------------------------------------------------------

export interface ListProgressionRequirementsParams {
  episode?: number;
  page?: number;
  page_size?: number;
}

export async function listProgressionRequirements(
  params?: ListProgressionRequirementsParams
): Promise<PaginatedResponse<EpisodeProgressionRequirement>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/episode-progression-requirements/${qs}`);
  if (!res.ok) throw new Error('Failed to load progression requirements');
  return res.json() as Promise<PaginatedResponse<EpisodeProgressionRequirement>>;
}

export async function createProgressionRequirement(
  data: Omit<EpisodeProgressionRequirement, 'id'>
): Promise<EpisodeProgressionRequirement> {
  const res = await apiFetch('/api/episode-progression-requirements/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Failed to create progression requirement');
  return res.json() as Promise<EpisodeProgressionRequirement>;
}

export async function deleteProgressionRequirement(id: number): Promise<void> {
  const res = await apiFetch(`/api/episode-progression-requirements/${id}/`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error(`Failed to delete progression requirement ${id}`);
}

// ---------------------------------------------------------------------------
// TransitionRequiredOutcome CRUD (Wave 9 author editor)
// ---------------------------------------------------------------------------

export interface ListTransitionRequiredOutcomesParams {
  transition?: number;
  page?: number;
  page_size?: number;
}

export async function listTransitionRequiredOutcomes(
  params?: ListTransitionRequiredOutcomesParams
): Promise<PaginatedResponse<TransitionRequiredOutcome>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/transition-required-outcomes/${qs}`);
  if (!res.ok) throw new Error('Failed to load transition required outcomes');
  return res.json() as Promise<PaginatedResponse<TransitionRequiredOutcome>>;
}

export async function createTransitionRequiredOutcome(
  data: Omit<TransitionRequiredOutcome, 'id'>
): Promise<TransitionRequiredOutcome> {
  const res = await apiFetch('/api/transition-required-outcomes/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Failed to create transition required outcome');
  return res.json() as Promise<TransitionRequiredOutcome>;
}

export async function deleteTransitionRequiredOutcome(id: number): Promise<void> {
  const res = await apiFetch(`/api/transition-required-outcomes/${id}/`, { method: 'DELETE' });
  if (!res.ok) throw new Error(`Failed to delete transition required outcome ${id}`);
}

// ---------------------------------------------------------------------------
// Story GM offer endpoints (Wave 5)
// ---------------------------------------------------------------------------

/**
 * POST /api/stories/{id}/assign-to-owner/
 * Body: { owner: "character" | "group" | "global", character_sheet?: number,
 *         gm_table?: number }
 * Lifts a story out of UNASSIGNED. Returns 200 with the updated Story.
 * Re-assigning an already-assigned story is rejected by the backend with 400;
 * the caller surfaces that error — no special handling here.
 */
export async function assignStory(storyId: number, body: AssignStoryBody): Promise<Story> {
  const res = await apiFetch(`/api/stories/${storyId}/assign-to-owner/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // Preserve the response for the caller to inspect field errors
    // (OwnerAssignDialog surfaces the re-assign-guard 400 message).
    const err = new Error('Failed to assign story to owner') as Error & {
      response?: Response;
    };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<Story>;
}

/**
 * POST /api/stories/{id}/detach-from-table/
 * Clears story.primary_table. Returns 200 with updated Story.
 */
export async function detachStoryFromTable(storyId: number): Promise<Story> {
  const res = await apiFetch(`/api/stories/${storyId}/detach-from-table/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error('Failed to detach story from table');
  return res.json() as Promise<Story>;
}

/**
 * POST /api/stories/{id}/offer-to-gm/
 * Body: { gm_profile_id: number, message?: string }
 * Returns 201 with the created StoryGMOffer.
 */
export async function offerStoryToGM(
  storyId: number,
  body: OfferStoryToGMBody
): Promise<StoryGMOffer> {
  const res = await apiFetch(`/api/stories/${storyId}/offer-to-gm/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // The response carries the server's sentence, which ChangeMyGMDialog shows.
    const err = new Error('Failed to offer story to GM') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<StoryGMOffer>;
}

export interface ListStoryGMOffersParams {
  status?: string;
  story?: number;
  offered_to?: number;
  offered_by_account?: number;
  page?: number;
  page_size?: number;
}

/**
 * GET /api/story-gm-offers/
 * Queryset is auto-scoped by the backend (GM sees received; player sees made; staff sees all).
 */
export async function listStoryGMOffers(
  params?: ListStoryGMOffersParams
): Promise<PaginatedResponse<StoryGMOffer>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/story-gm-offers/${qs}`);
  if (!res.ok) throw new Error('Failed to load story GM offers');
  return res.json() as Promise<PaginatedResponse<StoryGMOffer>>;
}

/**
 * POST /api/story-gm-offers/{id}/accept/
 * Body: { response_note?: string }
 * Returns 200 with updated StoryGMOffer.
 */
export async function acceptOffer(
  offerId: number,
  body?: RespondToOfferBody
): Promise<StoryGMOffer> {
  const res = await apiFetch(`/api/story-gm-offers/${offerId}/accept/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body ?? {}),
  });
  if (!res.ok) throw new Error('Failed to accept offer');
  return res.json() as Promise<StoryGMOffer>;
}

/**
 * POST /api/story-gm-offers/{id}/decline/
 * Body: { response_note?: string }
 * Returns 200 with updated StoryGMOffer.
 */
export async function declineOffer(
  offerId: number,
  body?: RespondToOfferBody
): Promise<StoryGMOffer> {
  const res = await apiFetch(`/api/story-gm-offers/${offerId}/decline/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body ?? {}),
  });
  if (!res.ok) throw new Error('Failed to decline offer');
  return res.json() as Promise<StoryGMOffer>;
}

/**
 * POST /api/story-gm-offers/{id}/withdraw/
 * No body required. Returns 200 with updated StoryGMOffer.
 */
export async function withdrawOffer(offerId: number): Promise<StoryGMOffer> {
  const res = await apiFetch(`/api/story-gm-offers/${offerId}/withdraw/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error('Failed to withdraw offer');
  return res.json() as Promise<StoryGMOffer>;
}

// ---------------------------------------------------------------------------
// GM Profile search endpoint (Wave 5 — for offer-to-GM picker)
// ---------------------------------------------------------------------------

export interface ListGMProfilesParams {
  search?: string;
  page?: number;
  page_size?: number;
}

/**
 * GET /api/gm/profiles/
 * Read-only list of approved GM profiles, searchable by username.
 * Available to any authenticated user for the offer-to-GM picker.
 */
export async function listGMProfiles(
  params?: ListGMProfilesParams
): Promise<PaginatedResponse<GMProfile>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/gm/profiles/${qs}`);
  if (!res.ok) throw new Error('Failed to load GM profiles');
  return res.json() as Promise<PaginatedResponse<GMProfile>>;
}

// ---------------------------------------------------------------------------
// Story OOC sender (Wave 8)
// ---------------------------------------------------------------------------

export interface SendStoryOOCBody {
  body: string;
  ooc_note?: string;
}

/**
 * POST /api/stories/{id}/send-ooc/
 * Lead GM / staff sends a story-scoped OOC notice.
 * Returns 201 with the created NarrativeMessage.
 */
export async function sendStoryOOC(
  storyId: number,
  data: SendStoryOOCBody
): Promise<NarrativeMessageResponse> {
  const res = await apiFetch(`/api/stories/${storyId}/send-ooc/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = new Error('Failed to send OOC notice') as Error & { status?: number };
    err.status = res.status;
    throw err;
  }
  return res.json() as Promise<NarrativeMessageResponse>;
}

/**
 * Minimal NarrativeMessage shape returned by send-ooc.
 * The backend returns the full NarrativeMessage serializer output.
 */
export interface NarrativeMessageResponse {
  id: number;
  body: string;
  category: string;
  sent_by_person: boolean;
  related_story: number | null;
  related_beat_completion: number | null;
  related_episode_resolution: number | null;
  sent_at: string;
}

/**
 * POST /api/stories/expire-overdue-beats/
 * Staff-only trigger. Returns { expired_count: number }.
 */
export async function expireOverdueBeats(): Promise<{ expired_count: number }> {
  const res = await apiFetch('/api/stories/expire-overdue-beats/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error('Failed to expire overdue beats');
  return res.json() as Promise<{ expired_count: number }>;
}

// ---------------------------------------------------------------------------
// Era CRUD and lifecycle actions (Wave 6)
// ---------------------------------------------------------------------------

export interface ListErasParams {
  status?: string;
  season_number?: number;
  ordering?: string;
  page?: number;
  page_size?: number;
}

export async function listEras(params?: ListErasParams): Promise<PaginatedResponse<Era>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/eras/${qs}`);
  if (!res.ok) throw new Error('Failed to load eras');
  return res.json() as Promise<PaginatedResponse<Era>>;
}

export async function getEra(id: number): Promise<Era> {
  const res = await apiFetch(`/api/eras/${id}/`);
  if (!res.ok) throw new Error(`Failed to load era ${id}`);
  return res.json() as Promise<Era>;
}

export async function createEra(data: EraCreateBody): Promise<Era> {
  const res = await apiFetch('/api/eras/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Failed to create era');
  return res.json() as Promise<Era>;
}

export async function updateEra(id: number, data: Partial<EraCreateBody>): Promise<Era> {
  const res = await apiFetch(`/api/eras/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(`Failed to update era ${id}`);
  return res.json() as Promise<Era>;
}

export async function deleteEra(id: number): Promise<void> {
  const res = await apiFetch(`/api/eras/${id}/`, { method: 'DELETE' });
  if (!res.ok) throw new Error(`Failed to delete era ${id}`);
}

/**
 * POST /api/eras/{id}/advance/
 * Staff-only. Closes current ACTIVE era, activates this UPCOMING era.
 * Returns 200 with updated Era on success, 400 on invalid state.
 */
export async function advanceEra(id: number): Promise<Era> {
  const res = await apiFetch(`/api/eras/${id}/advance/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) await throwApiError(res, `Failed to advance era ${id}`);
  return res.json() as Promise<Era>;
}

/**
 * POST /api/eras/{id}/archive/
 * Staff-only. Marks era CONCLUDED without advancing to a new one.
 * Returns 200 with updated Era on success, 400 on invalid state.
 */
export async function archiveEra(id: number): Promise<Era> {
  const res = await apiFetch(`/api/eras/${id}/archive/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) await throwApiError(res, `Failed to archive era ${id}`);
  return res.json() as Promise<Era>;
}

// ---------------------------------------------------------------------------
// StoryNote — OOC authorial memory (append-only; list + create only)
// ---------------------------------------------------------------------------

export interface ListStoryNotesParams {
  story?: number;
  ordering?: string;
  page?: number;
  page_size?: number;
}

/**
 * GET /api/story-notes/?story=<id>
 * Append-only OOC authorial notes. Access is gated server-side by
 * CanAccessStoryNotes (staff, story owner, or active/Lead GM of the story).
 */
export async function listStoryNotes(
  params?: ListStoryNotesParams
): Promise<PaginatedResponse<StoryNote>> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/story-notes/${qs}`);
  if (!res.ok) throw new Error('Failed to load story notes');
  return res.json() as Promise<PaginatedResponse<StoryNote>>;
}

/**
 * POST /api/story-notes/
 * Body: { story: number, body: string }. author_account is set server-side.
 * Returns 201 with the created StoryNote.
 */
export async function createStoryNote(body: StoryNoteRequest): Promise<StoryNote> {
  const res = await apiFetch('/api/story-notes/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error('Failed to create story note');
  return res.json() as Promise<StoryNote>;
}

// ---------------------------------------------------------------------------
// StoryProtectedSubject — GM-authored custody protection (#2001 Task 6/8)
// ---------------------------------------------------------------------------

export interface ListProtectedSubjectsParams {
  story?: number;
  subject_kind?: string;
  is_active?: boolean;
  ordering?: string;
  page?: number;
  page_size?: number;
}

/** GET /api/protected-subjects/ — owner/lead-GM scoped; staff sees all. */
export async function listProtectedSubjects(
  params?: ListProtectedSubjectsParams
): Promise<PaginatedProtectedSubjectList> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/protected-subjects/${qs}`);
  if (!res.ok) throw new Error('Failed to load protected subjects');
  return res.json() as Promise<PaginatedProtectedSubjectList>;
}

export async function createProtectedSubject(
  body: ProtectedSubjectCreateBody
): Promise<ProtectedSubject> {
  const res = await apiFetch('/api/protected-subjects/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // Preserve the response so the form dialog can surface DRF field errors
    // (non_field_errors carries the exactly-one-subject validation message).
    const err = new Error('Failed to create protected subject') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<ProtectedSubject>;
}

/** PATCH /api/protected-subjects/{id}/ — e.g. `{ is_active: true }` to reactivate. */
export async function updateProtectedSubject(
  id: number,
  body: ProtectedSubjectUpdateBody
): Promise<ProtectedSubject> {
  const res = await apiFetch(`/api/protected-subjects/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error('Failed to update protected subject');
  return res.json() as Promise<ProtectedSubject>;
}

/**
 * DELETE /api/protected-subjects/{id}/ — soft-deactivate (`is_active=False`),
 * never a hard delete server-side. Returns 204.
 */
export async function deactivateProtectedSubject(id: number): Promise<void> {
  const res = await apiFetch(`/api/protected-subjects/${id}/`, { method: 'DELETE' });
  if (!res.ok) throw new Error('Failed to deactivate protected subject');
}

// ---------------------------------------------------------------------------
// CustodyClearance — cross-story clearance lifecycle (#2001 Task 6/8)
// ---------------------------------------------------------------------------

export interface ListCustodyClearancesParams {
  protected_subject?: number;
  scope?: string;
  status?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
}

/** GET /api/custody-clearances/ — requester's own + stories they own/lead; staff sees all. */
export async function listCustodyClearances(
  params?: ListCustodyClearancesParams
): Promise<PaginatedCustodyClearanceList> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/custody-clearances/${qs}`);
  if (!res.ok) throw new Error('Failed to load custody clearances');
  return res.json() as Promise<PaginatedCustodyClearanceList>;
}

/**
 * POST /api/custody-clearances/ — request_clearance, one row per matched
 * protection. Returns a bare array (never paginated) — see
 * CustodyClearanceViewSet.create's docstring for the pk-vs-identity paths.
 */
export async function requestClearance(body: RequestClearanceBody): Promise<CustodyClearance[]> {
  const res = await apiFetch('/api/custody-clearances/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = new Error('Failed to request clearance') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CustodyClearance[]>;
}

/** POST /api/custody-clearances/{id}/grant/ — custodian GM grants a PENDING request. */
export async function grantClearance(
  id: number,
  body: ClearanceDecisionBody
): Promise<CustodyClearance> {
  const res = await apiFetch(`/api/custody-clearances/${id}/grant/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = new Error('Failed to grant clearance') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CustodyClearance>;
}

/** POST /api/custody-clearances/{id}/deny/ — custodian GM denies a PENDING request. */
export async function denyClearance(
  id: number,
  body: ClearanceDecisionBody
): Promise<CustodyClearance> {
  const res = await apiFetch(`/api/custody-clearances/${id}/deny/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = new Error('Failed to deny clearance') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CustodyClearance>;
}

/** POST /api/custody-clearances/{id}/escalate/ — requester escalates to staff. */
export async function escalateClearance(id: number): Promise<CustodyClearance> {
  const res = await apiFetch(`/api/custody-clearances/${id}/escalate/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) {
    const err = new Error('Failed to escalate clearance') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CustodyClearance>;
}

/** POST /api/custody-clearances/{id}/resolve/ — staff tiebreak on an ESCALATED request. */
export async function resolveClearance(
  id: number,
  body: ClearanceResolveBody
): Promise<CustodyClearance> {
  const res = await apiFetch(`/api/custody-clearances/${id}/resolve/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = new Error('Failed to resolve clearance') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CustodyClearance>;
}

/** POST /api/custody-clearances/{id}/revoke/ — soft-revoke a GRANTED clearance. */
export async function revokeClearance(id: number): Promise<CustodyClearance> {
  const res = await apiFetch(`/api/custody-clearances/${id}/revoke/`, {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify({}),
  });
  if (!res.ok) {
    const err = new Error('Failed to revoke clearance') as Error & { response?: Response };
    err.response = res;
    throw err;
  }
  return res.json() as Promise<CustodyClearance>;
}

// ---------------------------------------------------------------------------
// Stakes - the stakes-contract editor (#1770 pillars 1/2/3/5/7/8; ASSET
// subject + npc_regard_delta + transitions_subject_asset widened #3561).
// Access delegation and locking mirror BeatViewSet's ownership chain and the
// #3562 open-activation lock; see the ViewSet docstrings in
// world/stories/views.py for the full gate list.
// ---------------------------------------------------------------------------

export interface ListStakesParams {
  beat?: number;
  subject_kind?: string;
  severity?: number;
  ordering?: string;
  page?: number;
  page_size?: number;
}

/** GET /api/stakes/ */
export async function listStakes(params?: ListStakesParams): Promise<PaginatedStakeList> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/stakes/${qs}`);
  if (!res.ok) await throwApiError(res, 'Failed to load stakes');
  return res.json() as Promise<PaginatedStakeList>;
}

/** POST /api/stakes/ */
export async function createStake(body: StakeRequestBody): Promise<Stake> {
  const res = await apiFetch('/api/stakes/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to create stake');
  return res.json() as Promise<Stake>;
}

/** PATCH /api/stakes/{id}/ */
export async function updateStake(id: number, body: StakeUpdateBody): Promise<Stake> {
  const res = await apiFetch(`/api/stakes/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, `Failed to update stake ${id}`);
  return res.json() as Promise<Stake>;
}

/** DELETE /api/stakes/{id}/ */
export async function deleteStake(id: number): Promise<void> {
  const res = await apiFetch(`/api/stakes/${id}/`, { method: 'DELETE' });
  if (!res.ok) await throwApiError(res, `Failed to delete stake ${id}`);
}

export interface ListStakeResolutionsParams {
  stake?: number;
  column?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
}

/** GET /api/stake-resolutions/ */
export async function listStakeResolutions(
  params?: ListStakeResolutionsParams
): Promise<PaginatedStakeResolutionList> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/stake-resolutions/${qs}`);
  if (!res.ok) await throwApiError(res, 'Failed to load stake resolutions');
  return res.json() as Promise<PaginatedStakeResolutionList>;
}

/** POST /api/stake-resolutions/ */
export async function createStakeResolution(
  body: StakeResolutionRequestBody
): Promise<StakeResolution> {
  const res = await apiFetch('/api/stake-resolutions/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to create stake resolution');
  return res.json() as Promise<StakeResolution>;
}

/** PATCH /api/stake-resolutions/{id}/ */
export async function updateStakeResolution(
  id: number,
  body: StakeResolutionUpdateBody
): Promise<StakeResolution> {
  const res = await apiFetch(`/api/stake-resolutions/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, `Failed to update stake resolution ${id}`);
  return res.json() as Promise<StakeResolution>;
}

/** DELETE /api/stake-resolutions/{id}/ */
export async function deleteStakeResolution(id: number): Promise<void> {
  const res = await apiFetch(`/api/stake-resolutions/${id}/`, { method: 'DELETE' });
  if (!res.ok) await throwApiError(res, `Failed to delete stake resolution ${id}`);
}

export interface ListStakeRewardLinesParams {
  resolution?: number;
  sink?: string;
  ordering?: string;
  page?: number;
  page_size?: number;
}

/** GET /api/stake-reward-lines/ */
export async function listStakeRewardLines(
  params?: ListStakeRewardLinesParams
): Promise<PaginatedStakeRewardLineList> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/stake-reward-lines/${qs}`);
  if (!res.ok) await throwApiError(res, 'Failed to load stake reward lines');
  return res.json() as Promise<PaginatedStakeRewardLineList>;
}

/** POST /api/stake-reward-lines/ */
export async function createStakeRewardLine(
  body: StakeRewardLineRequestBody
): Promise<StakeRewardLine> {
  const res = await apiFetch('/api/stake-reward-lines/', {
    method: 'POST',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to create stake reward line');
  return res.json() as Promise<StakeRewardLine>;
}

/** PATCH /api/stake-reward-lines/{id}/ */
export async function updateStakeRewardLine(
  id: number,
  body: StakeRewardLineUpdateBody
): Promise<StakeRewardLine> {
  const res = await apiFetch(`/api/stake-reward-lines/${id}/`, {
    method: 'PATCH',
    headers: jsonHeaders(),
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, `Failed to update stake reward line ${id}`);
  return res.json() as Promise<StakeRewardLine>;
}

/** DELETE /api/stake-reward-lines/{id}/ */
export async function deleteStakeRewardLine(id: number): Promise<void> {
  const res = await apiFetch(`/api/stake-reward-lines/${id}/`, { method: 'DELETE' });
  if (!res.ok) await throwApiError(res, `Failed to delete stake reward line ${id}`);
}

export interface ListStakeTemplatesParams {
  subject_kind?: string;
  is_active?: boolean;
  severity?: number;
  ordering?: string;
  page?: number;
  page_size?: number;
}

/** GET /api/stake-templates/ - the GM-facing stake catalog (read-only here; staff-authored). */
export async function listStakeTemplates(
  params?: ListStakeTemplatesParams
): Promise<PaginatedStakeTemplateList> {
  const qs = buildQueryString(
    (params as Record<string, string | number | boolean | undefined>) ?? {}
  );
  const res = await apiFetch(`/api/stake-templates/${qs}`);
  if (!res.ok) await throwApiError(res, 'Failed to load stake templates');
  return res.json() as Promise<PaginatedStakeTemplateList>;
}

/** GET /api/beats/{id}/stakes-summary/ - what this beat wagers (#1770 pillar 9). */
export async function getStakesSummary(beatId: number): Promise<StakesSummary> {
  const res = await apiFetch(`/api/beats/${beatId}/stakes-summary/`);
  if (!res.ok) await throwApiError(res, `Failed to load stakes summary for beat ${beatId}`);
  return res.json() as Promise<StakesSummary>;
}

/**
 * GET /api/assets/?name= (#3561) - name search over NPCAsset for the stakes
 * editor's ASSET subject picker. Staff and any GMProfile holder (any level)
 * see every asset by name; other authenticated users still only see the
 * assets they personally promoted (world.assets.views.NPCAssetViewSet's
 * pre-existing "my assets" scope, widened for GM/staff callers) - see that
 * ViewSet's docstring.
 */
export async function searchNpcAssets(query: string): Promise<EntitySearchResult[]> {
  const res = await apiFetch(`/api/assets/?name=${encodeURIComponent(query)}`);
  if (!res.ok) await throwApiError(res, 'Failed to search NPC assets');
  const data = (await res.json()) as PaginatedResponse<components['schemas']['NPCAsset']>;
  return data.results.map((row) => ({
    id: row.id,
    name: row.asset_persona_name,
    hint: row.status_display,
  }));
}

/**
 * GET /api/items/templates/?name= (#3566) - name search over the
 * item-template catalog for the ITEM reward-line picker. Mirrors
 * gm-adjudication/api.ts's getItemTemplateCatalog, adapted to
 * EntitySearchResult (hint = the template's gold value, the amount the
 * server pins an ITEM reward line's payout to).
 */
export async function searchItemTemplates(query: string): Promise<EntitySearchResult[]> {
  const params = new URLSearchParams({ name: query });
  const res = await apiFetch(`/api/items/templates/?${params.toString()}`);
  if (!res.ok) await throwApiError(res, 'Failed to search item templates');
  const data = (await res.json()) as PaginatedResponse<components['schemas']['ItemTemplateList']>;
  return data.results.map((row) => ({
    id: row.id,
    name: row.name,
    hint: String(row.value),
  }));
}

/** GET /api/items/templates/{id}/ (#3566) - resolves an item template id to its display name. */
export async function resolveItemTemplateById(id: number): Promise<EntitySearchResult | null> {
  const res = await apiFetch(`/api/items/templates/${id}/`);
  if (!res.ok) return null;
  const row = (await res.json()) as components['schemas']['ItemTemplateDetail'];
  return { id: row.id, name: row.name, hint: String(row.value) };
}

/**
 * GET /api/clues/search/?q= (#3566) - GM-only clue search for the CLUE
 * reward-line picker; a bare array response, not paginated. No retrieve-by-id
 * route exists, so unlike item templates there is no `resolveById` adapter -
 * an existing CLUE line's name comes from `StakeRewardLine.clue_name` instead.
 */
export async function searchClues(query: string): Promise<EntitySearchResult[]> {
  const res = await apiFetch(`/api/clues/search/?q=${encodeURIComponent(query)}`);
  if (!res.ok) await throwApiError(res, 'Failed to search clues');
  const data = (await res.json()) as components['schemas']['ClueSearchResult'][];
  return data.map((row) => ({ id: row.id, name: row.name, hint: row.target_kind }));
}

/**
 * Codex entry search for the CODEX reward-line picker (#3566) - reuses the
 * codex app's own `searchEntries` rather than a new endpoint.
 */
export async function searchCodexEntries(query: string): Promise<EntitySearchResult[]> {
  const entries = await searchCodexEntriesApi(query);
  return entries.map((entry) => ({ id: entry.id, name: entry.name }));
}
