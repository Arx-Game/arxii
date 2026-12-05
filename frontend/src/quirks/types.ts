/**
 * Types for a character's likes and struggles, their reveries and the context of a check
 * (#5381).
 *
 * `Quirk`, `Reveries` and the feed row's `check_context` are the generated shapes
 * (`world.quirks.serializers`, `world.quirks.readers.check_context_payload`). The context a
 * roll's set-up holds, `CheckContextDraft`, is this client's own.
 */

import type { components } from '@/generated/api';

/** One like or struggle as its own player reads it. */
export type Quirk = components['schemas']['Quirk'];

/** `GET /api/quirks/my-quirks/`: every quirk the character holds, whatever its status. */
export type MyQuirksResponse = components['schemas']['QuirkList'];

/** `GET /api/quirks/reveries/`: how many the character holds and the most they may hold. */
export type Reveries = components['schemas']['Reveries'];

/**
 * What this viewer may read of the goal, like or struggle a roll or a pose was about, and
 * whether a reverie was spent on it. Null for a viewer the server sends nothing to.
 */
export type CheckContextPayload = NonNullable<
  components['schemas']['InteractionList']['check_context']
>;

/** One entry a roll or a pose was about, as the server names it for this viewer. */
export type EntryTag = CheckContextPayload['tags'][number];

/**
 * The context a roll's set-up holds before it is sent: at most one goal, at most one like or
 * struggle, and whether a reverie is spent on the roll.
 */
export interface CheckContextDraft {
  goalId: number | null;
  quirkId: number | null;
  spendReverie: boolean;
}

/** The two fields a pose with no roll may carry. */
export interface EntryTagFields {
  tag_goal_id?: number;
  tag_quirk_id?: number;
}

/** The three fields every roll path takes. Each is left out unless the player set it. */
export interface CheckContextFields extends EntryTagFields {
  spend_reverie?: true;
}
