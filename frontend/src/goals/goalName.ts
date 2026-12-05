/**
 * How a goal is named and ordered wherever it is listed (#3621, #5381): "Short term 1:
 * <title>", short term before long term, each in the player's own numbering. The goals
 * panel and the Context of a roll both read these.
 */

import type { CharacterGoal, GoalHorizon } from './types';

export const HORIZON_LABEL: Record<GoalHorizon, string> = {
  short_term: 'Short term',
  long_term: 'Long term',
};

export const HORIZONS: GoalHorizon[] = ['short_term', 'long_term'];

export function goalName(goal: CharacterGoal): string {
  return `${HORIZON_LABEL[goal.horizon]} ${goal.ordinal}: ${goal.title}`;
}

/** Short term before long term, each in the player's own numbering. */
export function inListOrder(goals: CharacterGoal[]): CharacterGoal[] {
  return HORIZONS.flatMap((horizon) =>
    goals.filter((goal) => goal.horizon === horizon).sort((a, b) => a.ordinal - b.ordinal)
  );
}
