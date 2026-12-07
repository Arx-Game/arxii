/**
 * How a goal is named and ordered wherever it is listed (#3621, #5381): "1. <title>",
 * in the player's own numbering. A character's goals are one list (the owner's ruling of
 * 2026-12-06 removed short term and long term), and the number is the server's
 * (`CharacterGoal.ordinal`), the one telnet names the goal by. The goals panel and the
 * Context of a roll both read these.
 */

import type { CharacterGoal } from './types';

export function goalName(goal: CharacterGoal): string {
  return `${goal.ordinal}. ${goal.title}`;
}

/** The goals in the player's own numbering. */
export function inListOrder(goals: CharacterGoal[]): CharacterGoal[] {
  return [...goals].sort((a, b) => a.ordinal - b.ordinal);
}
