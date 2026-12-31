import { createElement } from 'react';
import { ChallengeMeter } from '@/components/ChallengeMeter';
import { useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch } from '@/evennia_replacements/api';
import { readErrorDetail } from '@/lib/errors';
import { fetchAllPages } from '@/lib/pagination';
import type {
  PersonHere,
  PlayerAction,
  PlayerActionsResponse,
  ActionRequest,
  ActionRequestResponse,
  BoonAskPayload,
  BoonOptions,
  IncomingConsentRequest,
  Place,
  ConjureOffer,
  CastableTechnique,
  CastPullRequestBody,
  CastRequestBody,
  CastResponse,
  PendingActionTarget,
  SpeakerQueue,
  GameSession,
  TavernGame,
} from './actionTypes';
import type { CheckContextFields } from '@/quirks/types';

/**
 * Fetch unified available actions for a character.
 *
 * Calls GET /api/actions/characters/<characterId>/available/ — the unified
 * challenge + combat + registry availability endpoint introduced in the
 * unified-action-interface initiative.  Returns every entry: the pages past the first are read
 * too, since an entry left out reads as one the server would refuse.
 *
 * Each PlayerAction carries inline `target_spec`, `enhancements`, and `strain`
 * fields — the old `/api/action-requests/available/` endpoint and its
 * `fetchSceneActions` helper have been removed in favor of this unified shape.
 */
export async function fetchAvailableActions(characterId: number): Promise<PlayerActionsResponse> {
  // Pages of 100, the most the server gives: a GM in a staged room is offered many (#4675).
  const results = await fetchAllPages<PlayerAction>(
    `/api/actions/characters/${characterId}/available/?page_size=100`,
    'Failed to load available actions'
  );
  return { count: results.length, next: null, previous: null, results };
}

/**
 * Single source of truth for the available-actions cache (#2423 finding 5).
 * The key is intentionally UN-namespaced (`['available-actions', id]`) rather
 * than nested under a system prefix (e.g. `['combat', ...]`) because the
 * endpoint is an actions-registry surface shared by scenes/combat/battles —
 * every consumer must land on the same cache entry so a single invalidation
 * (e.g. useEndEncounter) reaches every mounted rail/panel.
 */
export const availableActionsKeys = {
  all: ['available-actions'] as const,
  forCharacter: (characterId: number) => [...availableActionsKeys.all, characterId] as const,
};

export interface AvailableActionsOptions {
  enabled?: boolean;
  staleTime?: number;
  refetchInterval?: number;
}

/**
 * Shared TanStack Query hook for the unified available-actions endpoint
 * (#2423 finding 5). Every consumer of GET
 * /api/actions/characters/<characterId>/available/ should go through this
 * hook rather than an inline `useQuery` — that's what keeps them all on the
 * one `availableActionsKeys` cache entry.
 */
export function useAvailableActionsQuery(
  characterId: number | null,
  options: AvailableActionsOptions = {}
) {
  return useQuery({
    queryKey: availableActionsKeys.forCharacter(characterId ?? 0),
    queryFn: () => fetchAvailableActions(characterId!),
    enabled: (options.enabled ?? true) && characterId !== null && characterId > 0,
    staleTime: options.staleTime ?? 10_000,
    refetchInterval: options.refetchInterval,
  });
}

/**
 * The people the character sees here, for the scene picker's target list.
 *
 * Calls GET /api/actions/characters/<characterId>/people-here/. The server builds the list,
 * so the browser never decides who may be targeted.
 */
export async function fetchPeopleHere(characterId: number): Promise<PersonHere[]> {
  const res = await apiFetch(`/api/actions/characters/${characterId}/people-here/`);
  if (!res.ok) throw new Error('Failed to load the people here');
  return res.json() as Promise<PersonHere[]>;
}

export const peopleHereKeys = {
  forCharacter: (characterId: number) => ['people-here', characterId] as const,
};

/** The people the character sees here (`fetchPeopleHere`), read while `enabled`. */
export function usePeopleHereQuery(characterId: number | null, enabled: boolean) {
  return useQuery({
    queryKey: peopleHereKeys.forCharacter(characterId ?? 0),
    queryFn: () => fetchPeopleHere(characterId!),
    enabled: enabled && characterId !== null && characterId > 0,
  });
}

/** The treat-condition action key — a backend registry key, not a UI string. */
export const TREAT_CONDITION_ACTION_KEY = 'treat_condition';

/** The Anima ritual with a partner (#5181) — a backend registry key, not a UI string. */
export const ANIMA_RITUAL_ACTION_KEY = 'anima_ritual';

/**
 * Copy a scalar field onto the request body only when it is defined.
 * Used by {@link createActionRequest} to map optional body fields onto the
 * backend serializer payload without inflating the caller's branching.
 */
function copyDefinedField(
  target: Record<string, unknown>,
  requestKey: string,
  value: unknown
): void {
  if (value !== undefined) target[requestKey] = value;
}

/**
 * Copy an array field onto the request body only when it is a non-empty array.
 * Mirrors the original `length > 0` guard so empty arrays are omitted.
 */
function copyDefinedNonEmptyArray(
  target: Record<string, unknown>,
  requestKey: string,
  value: unknown[] | undefined
): void {
  if (value !== undefined && value.length > 0) target[requestKey] = value;
}

export async function createActionRequest(
  sceneId: string,
  body: {
    action_key: string;
    /** Single-target dispatch — mutually exclusive with target_persona_ids. */
    target_persona_id?: number;
    /** Multi-target dispatch (#572) — mutually exclusive with target_persona_id. */
    target_persona_ids?: number[];
    technique_id?: number;
    /** The face the action is done as (`actingPersonaId`); null while it is not loaded. */
    initiator_persona?: number | null;
    /** Audience routing override (#903); omit to use the template default. */
    delivery?: string;
    /** Explicit WHISPER audience as persona ids (#907); empty/omitted = target alone. */
    delivery_receiver_ids?: number[];
    /**
     * Initiator effort level (EffortLevel).  Omit to use the MEDIUM default.
     * Values: very_low | low | medium | high | extreme.
     */
    effort_level?: string;
    /**
     * Treat-condition flow (#1486): the candidate treatment to attempt on the
     * target.  target_condition_instance_id, target_pending_alteration_id and
     * target_wound_id (#5436) are mutually exclusive — set the one matching
     * target_effect_type.
     */
    treatment_id?: number;
    target_condition_instance_id?: number;
    target_pending_alteration_id?: number;
    target_wound_id?: number;
    bond_thread_id?: number;
    /**
     * Technique-driven combat entrance (#2183): the freshly-created ENTRY pose
     * Interaction id, so `EntranceAction` can anchor the entrance to the pose
     * that announced it. Omit when the pose response didn't carry an id
     * (e.g. an ephemeral scene).
     */
    entry_interaction_id?: number;
    /**
     * Structured-ask payload (#2540) — only for action_key === 'boon'. Money
     * asks carry a sum_tier (never raw coppers); deed asks carry deed_text.
     */
    boon?: BoonAskPayload;
    /** Call on favor (#4333): the being whose favor is invoked before this action's check. */
    invoke_being_id?: number;
    /** The player's optional one line of how the invocation shows. */
    invoke_line?: string;
    /**
     * A thread pull declared on the action (#1919): kept with the request and charged when
     * the target accepts. A scene action's pull burns nothing, so `burn` is never sent here.
     */
    pull?: CastPullRequestBody;
    /**
     * What the action is for (#5381): the tail of the sentence the scene and the target
     * read ("into leaving with her"). One short line; the server writes the sentence.
     */
    aim?: string;
    /**
     * The `client_request_id` of the pose, say, whisper or table talk this action was sent
     * with (#5381). The server stores that interaction on the request, and its readers
     * read that the action is being tried until the target answers. Omit for an action
     * sent with nothing: the scene then reads nothing until the result.
     */
    interaction_request_id?: string;
  } & CheckContextFields
): Promise<ActionRequestResponse> {
  // Backend SceneActionRequestCreateSerializer expects:
  //   scene (int), target_persona (int) OR target_persona_ids (int[]),
  //   action_key (str), technique_id? (int).
  const requestBody: Record<string, unknown> = {
    scene: Number(sceneId),
    action_key: body.action_key,
  };
  copyDefinedField(requestBody, 'target_persona', body.target_persona_id);
  copyDefinedNonEmptyArray(requestBody, 'target_persona_ids', body.target_persona_ids);
  copyDefinedField(requestBody, 'technique_id', body.technique_id);
  copyDefinedField(requestBody, 'initiator_persona', body.initiator_persona ?? undefined);
  copyDefinedField(requestBody, 'delivery', body.delivery);
  copyDefinedNonEmptyArray(requestBody, 'delivery_receiver_ids', body.delivery_receiver_ids);
  copyDefinedField(requestBody, 'effort_level', body.effort_level);
  copyDefinedField(requestBody, 'treatment_id', body.treatment_id);
  copyDefinedField(requestBody, 'target_condition_instance_id', body.target_condition_instance_id);
  copyDefinedField(requestBody, 'target_pending_alteration_id', body.target_pending_alteration_id);
  copyDefinedField(requestBody, 'target_wound_id', body.target_wound_id);
  copyDefinedField(requestBody, 'bond_thread_id', body.bond_thread_id);
  copyDefinedField(requestBody, 'entry_interaction_id', body.entry_interaction_id);
  copyDefinedField(requestBody, 'boon', body.boon);
  copyDefinedField(requestBody, 'invoke_being_id', body.invoke_being_id);
  copyDefinedField(requestBody, 'invoke_line', body.invoke_line);
  copyDefinedField(requestBody, 'pull', body.pull);
  copyDefinedField(requestBody, 'aim', body.aim);
  copyDefinedField(requestBody, 'interaction_request_id', body.interaction_request_id);
  // The context of the action's roll (#5381): kept with the request until the target answers.
  copyDefinedField(requestBody, 'tag_goal_id', body.tag_goal_id);
  copyDefinedField(requestBody, 'tag_quirk_id', body.tag_quirk_id);
  copyDefinedField(requestBody, 'spend_reverie', body.spend_reverie);
  const res = await apiFetch('/api/action-requests/', {
    method: 'POST',
    body: JSON.stringify(requestBody),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to perform action');
  return res.json();
}

/**
 * Shared by createActionRequest's and respondToRequest's onSuccess handlers — an NPC
 * disposition shift (#2158) may follow either an auto-resolved create or a PC's accept.
 */
export function toastDispositionMessage(data: ActionRequestResponse) {
  if (data.result?.progress) {
    toast(createElement(ChallengeMeter, { meter: data.result.progress }));
  }
  if (data.result?.disposition_message) {
    toast.success(data.result.disposition_message);
  }
}

/**
 * The boon ask UI's display seam (#2540, #2540 slice 3): money sum tiers (concrete
 * coppers against THIS target — renders as 'Minor (50)' / 'Fair (200)' / 'Great
 * (500)'; empty means the target presents no money option at all), the static
 * material-category picker, and the asker's (`initiatorPersonaId`'s) pointer-known
 * items relevant to this target — held or in an accessible vault.
 */
export async function fetchBoonOptions(
  targetPersonaId: number,
  initiatorPersonaId: number
): Promise<BoonOptions> {
  const res = await apiFetch(
    `/api/action-requests/boon-options/?target_persona=${targetPersonaId}&initiator_persona=${initiatorPersonaId}`
  );
  if (!res.ok) await readErrorDetail(res, 'Failed to load boon options');
  return (await res.json()) as BoonOptions;
}

/**
 * Pending requests addressed to the viewer in this scene. `role=incoming` keeps only requests
 * whose target persona is one the account plays, so the person who asked for an action never
 * sees the partner's consent prompt on their own screen (the list also returns the account's
 * own outgoing requests).
 */
export async function fetchPendingRequests(sceneId: string): Promise<{ results: ActionRequest[] }> {
  const res = await apiFetch(`/api/action-requests/?scene=${sceneId}&status=pending&role=incoming`);
  if (!res.ok) throw new Error('Failed to load pending requests');
  return res.json();
}

/**
 * Account-wide pending-consent inbox (#2166) — the `ConsentAttentionNotifier`
 * counterpart to `fetchPendingRequests` above, but WITHOUT a `scene` filter:
 * `role=incoming` (SceneActionRequestFilter, #2166) narrows to requests
 * addressed to ANY of the requesting account's played characters, across
 * every scene. Server-side scoping (`get_account_personas`) means this never
 * returns another player's requests.
 */
export async function fetchIncomingConsentRequests(): Promise<{
  results: IncomingConsentRequest[];
}> {
  const res = await apiFetch('/api/action-requests/?status=pending&role=incoming');
  if (!res.ok) throw new Error('Failed to load incoming consent requests');
  return res.json();
}

export async function fetchPendingTargets(
  sceneId: string
): Promise<{ results: PendingActionTarget[] }> {
  const res = await apiFetch(`/api/action-targets/?scene=${sceneId}&status=pending`);
  if (!res.ok) throw new Error('Failed to load pending action targets');
  return res.json();
}

export async function respondToRequest(
  _sceneId: string,
  requestId: number,
  body: {
    accept: boolean;
    difficulty?: string;
    /**
     * Active resist effort (EffortLevel).  Plumbed now; resist UI in a later
     * task.
     */
    resist_effort?: string;
    /**
     * Per-target consent (#572): when responding to a multi-target action
     * request on behalf of a specific additional target, include that target's
     * persona id so the backend can record per-target acceptance.
     */
    target_persona_id?: number;
    /**
     * On deny, also add the initiator to this defender's antagonism blacklist for
     * the action's category (#1698). No-op on accept / when the action has no category.
     */
    blacklist_actor?: boolean;
  }
): Promise<ActionRequestResponse> {
  // Backend ConsentResponseSerializer expects: { decision: "accept" | "deny" }
  // Map the frontend { accept, difficulty, resist_effort } shape to the backend shape.
  const decision = body.accept ? 'accept' : 'deny';
  const requestBody: Record<string, unknown> = { decision };
  if (body.target_persona_id !== undefined) {
    requestBody.target_persona_id = body.target_persona_id;
  }
  if (body.difficulty !== undefined) {
    requestBody.difficulty = body.difficulty;
  }
  if (body.resist_effort !== undefined) {
    requestBody.resist_effort = body.resist_effort;
  }
  if (body.blacklist_actor) {
    requestBody.blacklist_actor = true;
  }
  const res = await apiFetch(`/api/action-requests/${requestId}/respond/`, {
    method: 'POST',
    body: JSON.stringify(requestBody),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to respond to action request');
  return res.json();
}

export async function fetchPlaces(sceneId: string): Promise<{ results: Place[] }> {
  // PlaceFilter supports ?room=X for filtering by room
  const res = await apiFetch(`/api/places/?room=${sceneId}`);
  if (!res.ok) throw new Error('Failed to load places');
  return res.json();
}

export async function joinPlace(_sceneId: string, placeId: number): Promise<void> {
  const res = await apiFetch(`/api/places/${placeId}/join/`, { method: 'POST' });
  if (!res.ok) await readErrorDetail(res, 'Failed to join place');
}

export async function leavePlace(_sceneId: string, placeId: number): Promise<void> {
  const res = await apiFetch(`/api/places/${placeId}/leave/`, { method: 'POST' });
  if (!res.ok) await readErrorDetail(res, 'Failed to leave place');
}

// ---------------------------------------------------------------------------
// Speaker queue API (#2356)
// ---------------------------------------------------------------------------

/** The room's open speaker line. The endpoint answers a bare array: at most one is open. */
export async function fetchSpeakerQueue(roomId: string): Promise<SpeakerQueue[]> {
  const res = await apiFetch(`/api/speaker-queues/?room=${roomId}`);
  if (!res.ok) throw new Error('Failed to load speaker queue');
  return res.json();
}

export async function openSpeakerQueue(roomId: number): Promise<void> {
  const res = await apiFetch('/api/speaker-queues/open/', {
    method: 'POST',
    body: JSON.stringify({ room_id: roomId }),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to open speaker queue');
}

export async function closeSpeakerQueue(queueId: number): Promise<void> {
  const res = await apiFetch(`/api/speaker-queues/${queueId}/close/`, { method: 'POST' });
  if (!res.ok) await readErrorDetail(res, 'Failed to close speaker queue');
}

export async function joinSpeakerQueue(queueId: number): Promise<void> {
  const res = await apiFetch(`/api/speaker-queues/${queueId}/join/`, { method: 'POST' });
  if (!res.ok) await readErrorDetail(res, 'Failed to join speaker queue');
}

export async function leaveSpeakerQueue(queueId: number): Promise<void> {
  const res = await apiFetch(`/api/speaker-queues/${queueId}/leave/`, { method: 'POST' });
  if (!res.ok) await readErrorDetail(res, 'Failed to leave speaker queue');
}

/** `speakerEntryId` is the entry shown as speaking: the server refuses once it has had its turn. */
export async function advanceSpeakerQueue(queueId: number, speakerEntryId: number): Promise<void> {
  const res = await apiFetch(`/api/speaker-queues/${queueId}/advance/`, {
    method: 'POST',
    body: JSON.stringify({ speaker_entry_id: speakerEntryId }),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to advance speaker queue');
}

export async function skipSpeakerInQueue(queueId: number, personaName: string): Promise<void> {
  const res = await apiFetch(`/api/speaker-queues/${queueId}/skip/`, {
    method: 'POST',
    body: JSON.stringify({ target_name: personaName }),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to skip speaker');
}

// ---------------------------------------------------------------------------
// Tavern games API (#3292)
// ---------------------------------------------------------------------------

export async function fetchTavernGames(): Promise<{ results: TavernGame[] }> {
  const res = await apiFetch('/api/tavern-games/games/');
  if (!res.ok) throw new Error('Failed to load tavern games');
  return res.json();
}

export async function fetchTavernGameSessions(roomId: string): Promise<{ results: GameSession[] }> {
  const res = await apiFetch(`/api/tavern-games/sessions/?room=${roomId}&state=open`);
  if (!res.ok) throw new Error('Failed to load tavern game sessions');
  return res.json();
}

export async function openTavernGameSession(
  placeId: number,
  gameId: number,
  ante: number
): Promise<GameSession> {
  const res = await apiFetch('/api/tavern-games/sessions/open/', {
    method: 'POST',
    body: JSON.stringify({ place: placeId, game: gameId, ante }),
  });
  if (!res.ok) throw new Error('Failed to open a tavern game table');
  return res.json();
}

export async function joinTavernGameSession(sessionId: number): Promise<GameSession> {
  const res = await apiFetch(`/api/tavern-games/sessions/${sessionId}/join/`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to join the table');
  return res.json();
}

export async function rollTavernGameSession(sessionId: number): Promise<GameSession> {
  const res = await apiFetch(`/api/tavern-games/sessions/${sessionId}/roll/`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to roll the dice');
  return res.json();
}

export async function leaveTavernGameSession(sessionId: number): Promise<GameSession> {
  const res = await apiFetch(`/api/tavern-games/sessions/${sessionId}/leave/`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to leave the table');
  return res.json();
}

/**
 * POST /api/action-requests/cast/ — submit a standalone technique cast.
 *
 * Routes per the consent/combat/immediate matrix:
 *   - self/room/no-target → resolves immediately (result in response)
 *   - benign at another PC → PENDING consent request (no result yet)
 *   - hostile at another PC → seeds/feeds a combat encounter
 */
export async function castTechnique(
  sceneId: string,
  params: {
    initiator_persona: number;
    technique_id: number;
    target_persona?: number | null;
    /** For FILTERED_GROUP casts: the subset of personas selected by the player. */
    target_persona_ids?: number[];
    pull?: CastPullRequestBody;
    /** #2901: which form to work — omit for the default. */
    use_base_form?: boolean;
    preferred_resonance_id?: number | null;
    /**
     * The caster's explicit consent (#3573) to hold a ward-bearing cast's
     * protective condition alive past zero anima via Soulfray. Only meaningful
     * when the cast technique's reactive_anima_cost is non-null.
     */
    soulfray_consented?: boolean;
  } & CheckContextFields
): Promise<CastResponse> {
  const body: CastRequestBody = {
    scene: Number(sceneId),
    initiator_persona: params.initiator_persona,
    technique_id: params.technique_id,
  };
  if (params.target_persona !== undefined) {
    body.target_persona = params.target_persona;
  }
  if (params.target_persona_ids !== undefined && params.target_persona_ids.length > 0) {
    body.target_persona_ids = params.target_persona_ids;
  }
  if (params.pull !== undefined) {
    body.pull = params.pull;
  }
  if (params.use_base_form) {
    body.use_base_form = true;
  }
  if (params.preferred_resonance_id != null) {
    body.preferred_resonance_id = params.preferred_resonance_id;
  }
  if (params.soulfray_consented) {
    body.soulfray_consented = true;
  }
  // The context of the cast's roll (#5381).
  if (params.tag_goal_id !== undefined) body.tag_goal_id = params.tag_goal_id;
  if (params.tag_quirk_id !== undefined) body.tag_quirk_id = params.tag_quirk_id;
  if (params.spend_reverie) body.spend_reverie = true;
  const res = await apiFetch('/api/action-requests/cast/', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to cast technique');
  return res.json();
}

/**
 * Fetch castable techniques for a given initiator persona.
 *
 * Calls GET /api/action-requests/castable-techniques/?initiator_persona=<id>
 * Returns only techniques with an action_template (castable standalone)
 * known by that character.
 */
export async function fetchCastableTechniques(
  initiatorPersonaId: number
): Promise<CastableTechnique[]> {
  const res = await apiFetch(
    `/api/action-requests/castable-techniques/?initiator_persona=${initiatorPersonaId}`
  );
  if (!res.ok) throw new Error('Failed to load castable techniques');
  return res.json() as Promise<CastableTechnique[]>;
}

/**
 * TanStack Query hook for castable techniques.
 * Mirrors the pattern used by fetchAvailableActions.
 */
export function useCastableTechniques(initiatorPersonaId: number | null) {
  return useQuery({
    queryKey: ['castable-techniques', initiatorPersonaId],
    queryFn: () => fetchCastableTechniques(initiatorPersonaId!),
    enabled: initiatorPersonaId !== null,
    // The card's warnings follow where she stands, so an opened card always reads again.
    staleTime: 0,
  });
}

/**
 * The gifts whose substance she can conjure here with no technique (#5018).
 *
 * GET /api/action-requests/conjure-offers/?initiator_persona=<id>. Priced by her own
 * control; never filtered by anima. Pressing one dispatches `conjure_substance`.
 */
export async function fetchConjureOffers(initiatorPersonaId: number): Promise<ConjureOffer[]> {
  const res = await apiFetch(
    `/api/action-requests/conjure-offers/?initiator_persona=${initiatorPersonaId}`
  );
  if (!res.ok) throw new Error('Failed to load your gift');
  return res.json() as Promise<ConjureOffer[]>;
}

export function useConjureOffers(initiatorPersonaId: number | null) {
  return useQuery({
    queryKey: ['conjure-offers', initiatorPersonaId],
    queryFn: () => fetchConjureOffers(initiatorPersonaId!),
    enabled: initiatorPersonaId !== null,
  });
}
