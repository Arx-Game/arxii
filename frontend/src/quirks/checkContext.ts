/**
 * The context of a check (#5381): what a roll's set-up holds and what it sends.
 *
 * Every roll a player chooses takes the same three optional fields (`tag_goal_id`,
 * `tag_quirk_id`, `spend_reverie`): the scene action, the cast, the plain roll, the mission
 * step and the combat action. A pose with no roll takes the first two. A request that names
 * nothing sends none of them, and the server then rolls as it always has.
 */

import type { CheckContextDraft, CheckContextFields, EntryTagFields } from './types';

/** The idle context: about nothing, no reverie spent. */
export const NO_CHECK_CONTEXT: CheckContextDraft = {
  goalId: null,
  quirkId: null,
  spendReverie: false,
};

/** The fields a pose with no roll carries for the draft: the goal and the like or struggle. */
export function entryTagFields(draft: CheckContextDraft): EntryTagFields {
  return {
    ...(draft.goalId !== null ? { tag_goal_id: draft.goalId } : {}),
    ...(draft.quirkId !== null ? { tag_quirk_id: draft.quirkId } : {}),
  };
}

/** The fields a roll carries for the draft: the two entries and the reverie. */
export function checkContextFields(draft: CheckContextDraft): CheckContextFields {
  return {
    ...entryTagFields(draft),
    ...(draft.spendReverie ? { spend_reverie: true as const } : {}),
  };
}

/** Whether the draft names anything at all. */
export function hasCheckContext(draft: CheckContextDraft): boolean {
  return draft.goalId !== null || draft.quirkId !== null || draft.spendReverie;
}
