/**
 * React Query hooks for the goals panel (#3045, #5381).
 */

import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import {
  completeGoal,
  createGoalJournalEntry,
  fetchGoalJournals,
  fetchMyGoals,
  updateMyGoals,
} from './api';
import type { CreateGoalJournalRequest, GoalInput, MyGoalsResponse } from './types';

const myGoalsKey = (characterId: number) => ['my-goals', characterId] as const;
const goalJournalsAllKey = (characterId: number) => ['goal-journals', characterId] as const;
const goalJournalsKey = (characterId: number, goalId: number | null) =>
  ['goal-journals', characterId, goalId] as const;

export function useMyGoalsQuery(characterId: number) {
  return useQuery({
    queryKey: myGoalsKey(characterId),
    queryFn: () => fetchMyGoals(characterId),
    enabled: characterId > 0,
  });
}

/**
 * The save and the completion both answer with the goals as they now stand, so the
 * answer is written into the cache as it is; the sheet shows goals too, so it is
 * asked for again.
 */
function writeGoals(queryClient: QueryClient, characterId: number, data: MyGoalsResponse) {
  queryClient.setQueryData<MyGoalsResponse>(myGoalsKey(characterId), {
    goals: data.goals,
    points_used: data.points_used,
    points_total: data.points_total,
    points_remaining: data.points_remaining,
    point_limit: data.point_limit,
  });
  queryClient.invalidateQueries({ queryKey: ['character-sheets'] });
}

/** Set the character's active goals at once (`POST /api/goals/my-goals/update/`). */
export function useUpdateGoalsMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (goals: GoalInput[]) => updateMyGoals(characterId, goals),
    onSuccess: (data) => writeGoals(queryClient, characterId, data),
  });
}

/** Mark one goal completed (`POST /api/goals/my-goals/{id}/complete/`). */
export function useCompleteGoalMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (goalId: number) => completeGoal(characterId, goalId),
    onSuccess: (data) => {
      writeGoals(queryClient, characterId, data);
      // The month's first completion pays XP.
      queryClient.invalidateQueries({ queryKey: ['account-progression'] });
    },
  });
}

/**
 * The journal entries the character has written, newest first; with `goalId`, the entries
 * about that one goal, which is what a goal's own page lists. Nothing is asked while no
 * character is known.
 */
export function useGoalJournalsQuery(characterId: number | null, goalId?: number) {
  return useQuery({
    queryKey: goalJournalsKey(characterId ?? 0, goalId ?? null),
    queryFn: () => fetchGoalJournals(characterId as number, goalId),
    enabled: characterId !== null && characterId > 0,
  });
}

export function useCreateGoalJournalMutation(characterId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateGoalJournalRequest) => createGoalJournalEntry(characterId, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: myGoalsKey(characterId) });
      queryClient.invalidateQueries({ queryKey: goalJournalsAllKey(characterId) });
      queryClient.invalidateQueries({ queryKey: ['account-progression'] });
    },
  });
}
