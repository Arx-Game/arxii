/**
 * API functions for the goals panel (#3045, #5381).
 *
 * `world.goals.views.CharacterGoalViewSet` / `GoalJournalViewSet` resolve the
 * acting character via the `X-Character-ID` header
 * (`web.api.mixins.CharacterContextMixin`) — same contract as
 * `magic/api.ts`'s Motif style / technique progress calls. A refusal arrives as a
 * 4xx `{detail}` and is thrown as an `ApiError` whose message is the server's sentence.
 */

import { apiFetch } from '@/evennia_replacements/api';
import { readErrorDetail } from '@/lib/errors';
import type {
  CompleteGoalResponse,
  CreateGoalJournalRequest,
  GoalInput,
  GoalJournalEntry,
  MyGoalsResponse,
} from './types';

function characterHeaders(characterId: number): HeadersInit {
  return { 'X-Character-ID': String(characterId) };
}

export async function fetchMyGoals(characterId: number): Promise<MyGoalsResponse> {
  const res = await apiFetch('/api/goals/my-goals/', { headers: characterHeaders(characterId) });
  if (!res.ok) await readErrorDetail(res, 'Failed to load goals');
  return res.json() as Promise<MyGoalsResponse>;
}

/** Set the character's active goals at once; the server checks the points. */
export async function updateMyGoals(
  characterId: number,
  goals: GoalInput[]
): Promise<MyGoalsResponse> {
  const res = await apiFetch('/api/goals/my-goals/update/', {
    method: 'POST',
    headers: characterHeaders(characterId),
    body: JSON.stringify({ goals }),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to save goals');
  return res.json() as Promise<MyGoalsResponse>;
}

/** Mark one active goal completed; `detail` is the line the player reads. */
export async function completeGoal(
  characterId: number,
  goalId: number
): Promise<CompleteGoalResponse> {
  const res = await apiFetch(`/api/goals/my-goals/${goalId}/complete/`, {
    method: 'POST',
    headers: characterHeaders(characterId),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to complete the goal');
  return res.json() as Promise<CompleteGoalResponse>;
}

/**
 * The journal entries the character has written, newest first; with `goalId`, the entries
 * about that one goal. The list also carries entries that name no goal.
 */
export async function fetchGoalJournals(
  characterId: number,
  goalId?: number
): Promise<GoalJournalEntry[]> {
  const suffix = goalId != null ? `?goal=${goalId}` : '';
  const res = await apiFetch(`/api/goals/journals/${suffix}`, {
    headers: characterHeaders(characterId),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to load journal entries');
  return res.json() as Promise<GoalJournalEntry[]>;
}

export async function createGoalJournalEntry(
  characterId: number,
  body: CreateGoalJournalRequest
): Promise<GoalJournalEntry> {
  const res = await apiFetch('/api/goals/journals/', {
    method: 'POST',
    headers: characterHeaders(characterId),
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to log goal progress');
  return res.json() as Promise<GoalJournalEntry>;
}
