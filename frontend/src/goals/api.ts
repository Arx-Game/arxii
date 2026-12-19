/**
 * API functions for the goals panel (#3045, #5381).
 *
 * `world.goals.views.CharacterGoalViewSet` / `GoalJournalViewSet` name the character in
 * the `?character_sheet=` query parameter (`MayPlayCatalogSheet`), because the character
 * sheet page can show any of the player's characters while the tab plays another. A refusal arrives as a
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

function withSheet(path: string, characterId: number): string {
  const separator = path.includes('?') ? '&' : '?';
  return `${path}${separator}character_sheet=${characterId}`;
}

export async function fetchMyGoals(characterId: number): Promise<MyGoalsResponse> {
  const res = await apiFetch(withSheet('/api/goals/my-goals/', characterId));
  if (!res.ok) await readErrorDetail(res, 'Failed to load goals');
  return res.json() as Promise<MyGoalsResponse>;
}

/** Set the character's active goals at once; the server checks the points. */
export async function updateMyGoals(
  characterId: number,
  goals: GoalInput[]
): Promise<MyGoalsResponse> {
  const res = await apiFetch(withSheet('/api/goals/my-goals/update/', characterId), {
    method: 'POST',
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
  const res = await apiFetch(withSheet(`/api/goals/my-goals/${goalId}/complete/`, characterId), {
    method: 'POST',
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
  const res = await apiFetch(withSheet(`/api/goals/journals/${suffix}`, characterId));
  if (!res.ok) await readErrorDetail(res, 'Failed to load journal entries');
  return res.json() as Promise<GoalJournalEntry[]>;
}

export async function createGoalJournalEntry(
  characterId: number,
  body: CreateGoalJournalRequest
): Promise<GoalJournalEntry> {
  const res = await apiFetch(withSheet('/api/goals/journals/', characterId), {
    method: 'POST',
    body: JSON.stringify(body),
  });
  if (!res.ok) await readErrorDetail(res, 'Failed to log goal progress');
  return res.json() as Promise<GoalJournalEntry>;
}
