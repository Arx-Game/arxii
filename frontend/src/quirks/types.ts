/**
 * Types for a character's likes and struggles, their reveries, the journal entries about
 * them and the context of a check (#5381).
 *
 * `Quirk`, `Reveries`, the journal shapes and the feed row's `check_context` are the
 * generated shapes (`world.quirks.serializers`,
 * `world.quirks.readers.check_context_payload`). The context a roll's set-up holds,
 * `CheckContextDraft`, is this client's own.
 */

import type { components } from '@/generated/api';

/** One like or struggle as its own player reads it. */
export type Quirk = components['schemas']['Quirk'];

/** A quirk is a like or a struggle (`world.quirks.constants.QuirkKind`). */
export type QuirkKind = Quirk['kind'];

/** `GET /api/quirks/my-quirks/`: every quirk the character holds, whatever its status. */
export type MyQuirksResponse = components['schemas']['QuirkList'];

/** `GET /api/quirks/reveries/`: how many the character holds and the most they may hold. */
export type Reveries = components['schemas']['Reveries'];

/**
 * One journal entry about a like or a struggle, as its own player reads it. It is the same
 * kind of entry a goal has (`GoalJournalEntry`), with the quirk it is about in place of the
 * goal; `quirk_kind` is a `Quirk['kind']` value.
 */
export type QuirkJournalEntry = components['schemas']['QuirkJournal'];

/** `GET /api/quirks/journals/`: one page of the character's entries, newest first. */
export type QuirkJournalPage = components['schemas']['PaginatedQuirkJournalList'];

/** `POST /api/quirks/journals/`: an entry about one of the writing character's own quirks. */
export type CreateQuirkJournalRequest = components['schemas']['QuirkJournalCreateRequest'];

/** `POST /api/quirks/my-quirks/`: a new like or struggle, private unless it says otherwise. */
export type CreateQuirkRequest = components['schemas']['QuirkCreateRequest'];

/**
 * `PATCH /api/quirks/my-quirks/{id}/`: any of a quirk's words, its status and who can see
 * it. A field left out keeps what the quirk has.
 */
export type UpdateQuirkRequest = components['schemas']['PatchedQuirkUpdateRequest'];

/**
 * One use of an entry, as its record lists it (`world.quirks.serializers.TaggedCheckSerializer`):
 * a roll, or an interaction with no roll. The generated shape calls every read-through
 * field a plain value, but the server sends null where there is none: no goal or no quirk
 * named, no stored interaction, and no check or result on a tag that had no roll.
 */
export type TaggedCheck = Omit<
  components['schemas']['TaggedCheck'],
  | 'goal_title'
  | 'quirk_name'
  | 'quirk_kind'
  | 'scene_id'
  | 'scene_name'
  | 'check_name'
  | 'outcome_name'
  | 'success_level'
> & {
  goal_title: string | null;
  quirk_name: string | null;
  quirk_kind: Quirk['kind'] | null;
  scene_id: number | null;
  scene_name: string | null;
  check_name: string | null;
  outcome_name: string | null;
  success_level: number | null;
};

/** `GET /api/quirks/tagged-checks/`: one page of a record, newest first. */
export type TaggedCheckPage = Omit<components['schemas']['PaginatedTaggedCheckList'], 'results'> & {
  results: TaggedCheck[];
};

/** Which entry's record is read: one goal's, or one like's or struggle's. */
export interface TaggedCheckFilters {
  goal?: number;
  quirk?: number;
}

/** What narrows the list: the entries about one quirk, or about one kind, and which page. */
export interface QuirkJournalFilters {
  quirk?: number;
  kind?: Quirk['kind'];
  page?: number;
}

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
