import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/evennia_replacements/api';
import { ApiError, throwApiError } from '@/lib/errors';
import type {
  GMStoryRailPayload,
  HighlightReel,
  Interaction,
  ReactionEmojiEntry,
  SceneRoundModeValue,
  SceneScenarioPayload,
  SceneStakesSummary,
} from './types';
import type { FeelingFields } from '@/magic/feeling';
import type { ReachFields } from '@/magic/reach';
import type { EntryTagFields } from '@/quirks/types';
import type { ReflectionFields } from '@/magic/reflection';
import type { SineatingFields } from '@/magic/sineating';
import { sceneFeedSceneKey } from '@/scenes/sceneFeedCache';

// ---------------------------------------------------------------------------
// Query key factory
// ---------------------------------------------------------------------------

/**
 * Query key factory for scene queries.
 *
 * detail(id) produces ['scene', String(id)], which matches the legacy raw-array
 * shape used in SceneDetailPage (`queryKey: ['scene', id]`). This factory was
 * introduced so the now-deleted CombatScenePage (#2197 folded its rail into
 * SceneDetailPage) shared the same cache entry as SceneDetailPage's own scene
 * query and avoided a double fetch. SceneDetailPage still uses the legacy
 * shape directly; refactor it to use this factory in a separate PR.
 */
export const sceneKeys = {
  all: ['scene'] as const,
  detail: (id: string | number) => ['scene', String(id)] as const,
};

export type {
  RosterEntryRef,
  SceneParticipant,
  SceneLocation,
  SceneListItem,
  SceneDetail,
  Interaction,
  HighlightReel,
  GMStoryRailPayload,
  SceneRoundModeValue,
  SceneScenarioPayload,
} from './types';

export async function fetchScenes(params: string) {
  const res = await apiFetch(`/api/scenes/?${params}`);
  if (!res.ok) throw new Error('Failed to load scenes');
  return res.json();
}

export async function fetchScene(id: string) {
  const res = await apiFetch(`/api/scenes/${id}/`);
  if (!res.ok) throw new ApiError('Failed to load scene', { status: res.status });
  return res.json();
}

export async function startScene(location: number) {
  const res = await apiFetch('/api/scenes/', {
    method: 'POST',
    body: JSON.stringify({ location_id: location }),
  });
  if (!res.ok) throw new Error('Failed to start scene');
  return res.json();
}

export interface SceneChanges {
  name?: string;
  description?: string;
  /** The level the scene's untargeted checks are measured from (#5405); null clears it. */
  level?: number | null;
}

export async function updateScene(id: string, data: SceneChanges) {
  const res = await apiFetch(`/api/scenes/${id}/`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });
  if (!res.ok) await throwApiError(res, 'Failed to update scene');
  return res.json();
}

export async function finishScene(id: string) {
  const res = await apiFetch(`/api/scenes/${id}/finish/`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to finish scene');
  return res.json();
}

export interface SetRoundModePayload {
  mode?: SceneRoundModeValue;
  advance_quorum_pct?: number;
  max_actions_per_round?: number;
  per_target_repeat_lock?: boolean;
}

export async function setRoundMode(id: string, payload: SetRoundModePayload) {
  const res = await apiFetch(`/api/scenes/${id}/set-round-mode/`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!res.ok) await throwApiError(res, 'Failed to set round mode');
  return res.json();
}

export async function fetchInteractions(sceneId: string, cursor?: string) {
  const url = new URL('/api/interactions/', window.location.origin);
  url.searchParams.set('scene', sceneId);
  if (cursor) url.searchParams.set('cursor', cursor);
  const res = await apiFetch(url.pathname + url.search);
  if (!res.ok) throw new Error('Failed to load interactions');
  return res.json();
}

/** Fetch a single interaction's full detail — used to reveal a sealed reel moment (#1241). */
export async function fetchInteraction(interactionId: number): Promise<Interaction> {
  const res = await apiFetch(`/api/interactions/${interactionId}/`);
  if (!res.ok) await throwApiError(res, 'Failed to load interaction');
  return res.json();
}

/** Fetch a scene's highlight reel: a sealed featured moment + a ranked index (#1241). */
export async function fetchHighlightReel(sceneId: string): Promise<HighlightReel> {
  const res = await apiFetch(`/api/scenes/${sceneId}/highlight-reel/`);
  if (!res.ok) throw new Error('Failed to load highlight reel');
  return res.json();
}

/**
 * Fetch the GM story rail payload (#3434): the running beat's authored
 * material, protected subjects, room clue placements, and present
 * participants, all gated per-viewer server-side. Returns null on 401/403 -
 * the caller (a GM without JUNIOR+ trust, or a merely-present GM) simply sees
 * no rail rather than an error, mirroring `fetchCharacterVitals`'s convention.
 */
export async function fetchGMStoryRail(sceneId: string): Promise<GMStoryRailPayload | null> {
  const res = await apiFetch(`/api/scenes/${sceneId}/gm-rail/`);
  if (res.status === 401 || res.status === 403 || res.status === 404) return null;
  if (!res.ok) throw new Error('Failed to load GM story rail');
  return res.json();
}

export function useGMStoryRailQuery(sceneId: string, enabled: boolean) {
  return useQuery<GMStoryRailPayload | null>({
    queryKey: ['scene-gm-rail', sceneId],
    queryFn: () => fetchGMStoryRail(sceneId),
    enabled,
    staleTime: 10_000,
  });
}

/**
 * Fetch the mission scenario a scene is running its beats on (#3565): the
 * running instance id, whether the scene's active encounter has it paused,
 * the participant-facing group-beat view, and (staff or viewers with
 * standing on the running story) the GM-only referee view. Returns null on
 * 401/403/404 - an anonymous viewer or a scene the caller cannot see simply
 * gets no scenario card, mirroring `fetchGMStoryRail`'s convention.
 */
export async function fetchSceneScenario(sceneId: string): Promise<SceneScenarioPayload | null> {
  const res = await apiFetch(`/api/scenes/${sceneId}/scenario/`);
  if (res.status === 401 || res.status === 403 || res.status === 404) return null;
  if (!res.ok) throw new Error('Failed to load scene scenario');
  return res.json();
}

export function useSceneScenarioQuery(sceneId: string, enabled: boolean) {
  return useQuery<SceneScenarioPayload | null>({
    queryKey: ['scene-scenario', sceneId],
    queryFn: () => fetchSceneScenario(sceneId),
    enabled,
    refetchInterval: 5_000,
  });
}

/**
 * Fetch what the scene's running beat wagers (#3561) - the party's opt-in
 * read. A player never receives the running beat id from any scene payload
 * (see `SceneDetail.running_beat`'s doc comment above), so this hits the
 * scene-scoped endpoint, which resolves the beat server-side, rather than
 * the beat-scoped `GET /api/beats/{id}/stakes-summary/`. Returns null on
 * 401/403/404, mirroring `fetchGMStoryRail`'s convention.
 */
export async function fetchSceneStakesSummary(sceneId: string): Promise<SceneStakesSummary | null> {
  const res = await apiFetch(`/api/scenes/${sceneId}/stakes-summary/`);
  if (res.status === 401 || res.status === 403 || res.status === 404) return null;
  if (!res.ok) throw new Error('Failed to load the scene stakes summary');
  return res.json();
}

export function useSceneStakesSummaryQuery(sceneId: string, enabled: boolean) {
  return useQuery<SceneStakesSummary | null>({
    queryKey: ['scene-stakes-summary', sceneId],
    queryFn: () => fetchSceneStakesSummary(sceneId),
    enabled,
  });
}

export interface InteractionReactionResponse {
  bump_applied: boolean;
  bump_message: string | null;
}

export async function postInteractionReaction(
  interactionId: number,
  emoji: string
): Promise<InteractionReactionResponse | null> {
  const res = await apiFetch('/api/interaction-reactions/', {
    method: 'POST',
    body: JSON.stringify({ interaction: interactionId, emoji }),
  });
  // Toggle returns 201 (created) or 204 (removed) — both are success
  if (!res.ok) await throwApiError(res, 'Failed to toggle reaction');
  return res.status === 204 ? null : res.json();
}

/** Fetch the active reaction-emoji catalog (#1699); valenced entries also nudge regard. */
export async function fetchReactionEmojiCatalog(): Promise<ReactionEmojiEntry[]> {
  const res = await apiFetch('/api/reaction-emoji/');
  if (!res.ok) throw new Error('Failed to load reaction emoji catalog');
  const data = (await res.json()) as { results: ReactionEmojiEntry[] };
  return data.results;
}

export interface PendingUnlinkedActionRow {
  id: number;
  content: string;
  mode: string;
  timestamp: string;
}

export async function fetchPendingUnlinkedActions(
  sceneId: string,
  personaId: number
): Promise<PendingUnlinkedActionRow[]> {
  const url = new URL('/api/interactions/', window.location.origin);
  url.searchParams.set('scene', sceneId);
  url.searchParams.set('persona', String(personaId));
  url.searchParams.set('mode', 'action');
  url.searchParams.set('without_pose_link', 'true');
  const res = await apiFetch(url.pathname + url.search);
  if (!res.ok) throw new Error('Failed to load pending unlinked actions');
  const data = (await res.json()) as { results: PendingUnlinkedActionRow[] };
  return data.results;
}

export interface SubmitPoseBody
  extends ReflectionFields, SineatingFields, ReachFields, FeelingFields, EntryTagFields {
  persona_id: number;
  scene_id?: number;
  content: string;
  /** When provided (including empty array), overrides auto-link. Omit to auto-link. */
  action_link_ids?: number[];
  /** PoseKind: 'entry' opens a Make-an-Entrance reaction window (#904). */
  pose_kind?: string;
  /**
   * Composer-mode @Name targets (#2156) — resolved server-side with the same
   * semantics as the WS `@Name`-prefix parser (unresolvable names are silently
   * skipped, not an error).
   */
  target_names?: string[];
  /**
   * Client-minted idempotency id for this send attempt (#3760 Task 16 fix —
   * `PoseSubmitSerializer.client_request_id` is a REQUIRED field server-side;
   * omitting it makes every REST pose submission fail its 400 validation).
   * Reused verbatim on an unmodified retry of the same content/context (see
   * `useDraftStore.beginSend`); a content change mints a fresh one.
   */
  client_request_id: string;
  /**
   * The pose being answered (#3787) -- `PoseSubmitSerializer.reply_to`
   * (`world/scenes/interaction_serializers.py`'s `ReplyTargetSerializer`)
   * already accepted this write-only field before this task; nothing on the
   * web composer ever actually sent it. `id`/`timestamp` mirror
   * `Interaction.reply_to`'s own shape (`scenes/types.ts`) so a row read
   * straight off the reader can be forwarded here verbatim.
   */
  reply_to?: { id: number; timestamp: string };
}

/**
 * The submit-pose response body (`InteractionListSerializer` output plus
 * `replayed`), or `{ ephemeral: true, replayed }` for ephemeral scenes that
 * never persist an Interaction row (#2156). `id` is what callers need to
 * link a follow-up action request (e.g. the technique-driven entrance's
 * `entry_interaction_id`, #2183). `replayed` (#3760 Task 4/16) is true when
 * this response is the SAME accepted submission being re-served for a
 * retried `client_request_id`, rather than a freshly created one.
 */
export interface SubmitPoseResult {
  id?: number;
  ephemeral?: boolean;
  replayed?: boolean;
  /** Told to the writer alone when the pose carried a reflection that was recorded (#5124). */
  reflection_line?: string;
  /** False when the pose posted but its reflection was not recorded; the line says why. */
  reflection_recorded?: boolean;
  /** Told to the writer alone when the pose carried a Sineating: what the plea or ritual did (#5177). */
  sineating_line?: string;
  /** False when the pose posted but the Sineating was not recorded; the line says why. */
  sineating_recorded?: boolean;
  /** Told to the writer alone when the pose carried a mark: what it paid, or why it did not (#5327). */
  mark_line?: string;
  /** False when the pose posted but its mark paid nothing; the line says why and what to do next. */
  mark_recorded?: boolean;
  /** Told to the writer alone when the pose posted but its declared feeling was refused (#5614). */
  mood_line?: string;
  /** False when the pose posted but the feeling was not recorded; `mood_line` says why. */
  mood_recorded?: boolean;
}

export async function submitPose(body: SubmitPoseBody): Promise<SubmitPoseResult> {
  const res = await apiFetch('/api/interactions/submit-pose/', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    // #3787 Screen 3 -- a reply-venue mismatch (`reply_to`) or an unreachable
    // named target (`target_names`) 400s with the typed `{code, field,
    // detail, hint}` body `interaction_views.py`'s `_refusal_response` builds
    // (both `InteractionThreadError` and `UnreachableError` route through
    // it). Use the server's own `hint` verbatim rather than inventing
    // wording -- it names the venue the player would actually need to reach.
    const data = (await res.json().catch(() => null)) as {
      detail?: string;
      hint?: string;
    } | null;
    const detail = data?.detail || 'Failed to submit pose';
    throw new Error(data?.hint ? `${detail} ${data.hint}` : detail);
  }
  return res.json();
}

/** The `PoseSubmissionDetailView` lookup response (#3760 Task 6). */
export interface PoseSubmissionLookup {
  interaction_id: number;
  replayed: boolean;
}

/**
 * "Did this send land?" — the composer's Check-status button (#3760 Task 11)
 * against the writer-only lookup endpoint (`GET
 * /api/play/submissions/{client_request_id}/`, Task 6). `null` means the
 * server has no record of this attempt — the caller can safely retry, since
 * the endpoint 404s both for "never received" and "not yours" alike (an
 * unfound row is never proof the send failed, only that nothing landed
 * *under this id*). Any other non-OK status is a real fetch failure.
 */
export async function fetchPoseSubmission(
  clientRequestId: string
): Promise<PoseSubmissionLookup | null> {
  const res = await apiFetch(`/api/play/submissions/${clientRequestId}/`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error('Failed to check submission status.');
  return res.json();
}

// ---------------------------------------------------------------------------
// Dramatic-moment types + tags (#1139)
// ---------------------------------------------------------------------------

export interface DramaticMomentType {
  id: number;
  label: string;
  description?: string;
  resonance: number;
  resonance_amount?: number;
  per_scene_cap?: number;
}

export async function fetchDramaticMomentTypes(): Promise<DramaticMomentType[]> {
  const res = await apiFetch('/api/magic/dramatic-moment-types/');
  if (!res.ok) throw new Error('Failed to load dramatic moment types');
  return res.json();
}

export async function postDramaticMomentTag(body: {
  moment_type: number;
  interaction?: number;
  character_sheet?: number;
  scene?: number;
  /** Any resonance, in her aura or not (#5327); left out, the moment type's own pays. */
  resonance?: number;
}): Promise<void> {
  const res = await apiFetch('/api/magic/dramatic-moment-tags/', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to tag dramatic moment');
}

// Dramatic-moment GM suggestions moved to the one GM prompt queue (#4101) —
// see `gmPromptQueries.ts` (`useGMPrompts`/`useConfirmGMPrompt`/
// `useDismissGMPrompt`/`useNarrateGMPrompt`) and `GMPromptQueue`/`GMPromptRow`.

export async function reactToWindow(
  windowId: number,
  body: { persona_id: number; choice: string }
): Promise<void> {
  const res = await apiFetch(`/api/reaction-windows/${windowId}/react/`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = (await res.json().catch(() => null)) as { detail?: string[] | string } | null;
    const detail = Array.isArray(data?.detail) ? data.detail[0] : data?.detail;
    throw new Error(detail || 'Failed to react');
  }
}

export async function reactToInteraction(body: {
  persona_id: number;
  interaction_id: number;
  kind: string;
  choice: string;
}): Promise<void> {
  const res = await apiFetch('/api/reaction-windows/react-to-interaction/', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = (await res.json().catch(() => null)) as { detail?: string[] | string } | null;
    const detail = Array.isArray(data?.detail) ? data.detail[0] : data?.detail;
    throw new Error(detail || 'Failed to react');
  }
}

/** `resonance` is left out for a pose that reached for one (#5308): the reach is what is endorsed. */
export async function createPoseEndorsement(body: { interaction: number; resonance?: number }) {
  const res = await apiFetch('/api/magic/pose-endorsements/', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) await throwApiError(res, 'Failed to endorse pose');
  return res.json();
}

export async function deletePoseEndorsement(id: number) {
  const res = await apiFetch(`/api/magic/pose-endorsements/${id}/`, { method: 'DELETE' });
  if (!res.ok) await throwApiError(res, 'Failed to withdraw endorsement');
}

/**
 * A pick on a pose that named no resonance waits for the poser (#5327). Changing it, accepting
 * it and declining it each answer with the endorsement, `awaiting_acceptance` included.
 */
export async function changePoseEndorsement(body: { id: number; resonance: number }) {
  const res = await apiFetch(`/api/magic/pose-endorsements/${body.id}/change/`, {
    method: 'POST',
    body: JSON.stringify({ resonance: body.resonance }),
  });
  if (!res.ok) await throwApiError(res, 'Failed to change your pick');
  return res.json();
}

export async function acceptPoseEndorsement(id: number) {
  const res = await apiFetch(`/api/magic/pose-endorsements/${id}/accept/`, { method: 'POST' });
  if (!res.ok) await throwApiError(res, 'Failed to accept that pick');
  return res.json();
}

export async function declinePoseEndorsement(id: number) {
  const res = await apiFetch(`/api/magic/pose-endorsements/${id}/decline/`, { method: 'POST' });
  if (!res.ok) await throwApiError(res, 'Failed to decline that pick');
  return res.json();
}

/** Staff and the scene's GM undo a resonance reward (#5327); answers with the grant. */
export async function undoResonanceGrant(grantId: number) {
  const res = await apiFetch(`/api/magic/resonance-grants/${grantId}/undo/`, { method: 'POST' });
  if (!res.ok) await throwApiError(res, 'Failed to undo that reward');
  return res.json();
}

export async function createSceneEntryEndorsement(body: {
  endorsee_sheet: number;
  scene: number;
  resonance: number;
}) {
  const res = await apiFetch('/api/magic/scene-entry-endorsements/', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error('Failed to endorse entry');
  return res.json();
}

export function useCreatePoseEndorsement(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createPoseEndorsement,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) }),
  });
}

export function useDeletePoseEndorsement(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deletePoseEndorsement,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) }),
  });
}

export function useChangePoseEndorsement(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: changePoseEndorsement,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) }),
  });
}

export function useAnswerPoseEndorsement(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, accept }: { id: number; accept: boolean }) =>
      accept ? acceptPoseEndorsement(id) : declinePoseEndorsement(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) }),
  });
}

export function useUndoResonanceGrant(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: undoResonanceGrant,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) }),
  });
}

export function useCreateSceneEntryEndorsement(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createSceneEntryEndorsement,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) }),
  });
}

/**
 * Style-presentation endorsement (#2031). Mirrors createSceneEntryEndorsement's
 * shape — endorser is resolved server-side; immutable (no retract). Backend
 * error messages are meaningful ("not wearing a bound style", etc.) and must
 * surface verbatim, so the `detail` string is extracted like setRoundMode's idiom.
 */
export async function createStyleEndorsement(body: {
  endorsee_sheet: number;
  scene: number;
  resonance: number;
}) {
  const res = await apiFetch('/api/magic/style-presentation-endorsements/', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = (await res.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(data?.detail || 'Failed to endorse style');
  }
  return res.json();
}

export function useCreateStyleEndorsement(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createStyleEndorsement,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: sceneFeedSceneKey(sceneId) }),
  });
}

export function useSetRoundMode(sceneId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: SetRoundModePayload) => setRoundMode(sceneId, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['scene', sceneId] }),
  });
}
