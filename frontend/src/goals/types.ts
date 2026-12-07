/**
 * Types for the goals panel (#3045, #5381).
 *
 * `CharacterGoalViewSet` / `GoalJournalViewSet` (`world.goals.views`) have no
 * `@extend_schema` and their responses aren't drf-spectacular-inferrable
 * (character-scoped `ViewSet`s, not `ModelViewSet`s), so these mirror
 * `world.goals.serializers.CharacterGoalSerializer` / `GoalInputSerializer` /
 * `GoalJournalSerializer` / `GoalJournalCreateSerializer` and
 * `world.goals.views.goals_payload` by hand rather than re-exporting a
 * generated component.
 */

/**
 * Who can see a goal, a like or a struggle (#5381), as
 * `world.secrets.entry_visibility_serializers` sends and takes it: private (which may be
 * marked shareable) or public, and a public entry is a rumor at a secret level or well
 * known. `public_reach` is blank while private; `secret_level` is set for a rumor alone.
 */
export interface EntryVisibilityFields {
  visibility: 'private' | 'public';
  is_shareable: boolean;
  public_reach: 'rumor' | 'well_known' | '';
  secret_level: number | null;
}

/** The least an active goal holds; mirrors `MIN_ACTIVE_GOAL_POINTS` on the server. */
export const MIN_GOAL_POINTS = 1;
/** Mirrors `GOAL_TITLE_MAX_LENGTH` on the server. */
export const GOAL_TITLE_MAX_LENGTH = 200;

/** Mirrors `world.goals.constants.GoalStatus`. Only active goals count toward goal points. */
export type GoalStatus = 'active' | 'inactive' | 'completed' | 'failed' | 'abandoned';

export interface CharacterGoal {
  id: number;
  title: string;
  description: string;
  /** The goal's number among the character's goals; telnet names the goal by it. */
  ordinal: number;
  points: number;
  status: GoalStatus;
  /** Who can see the goal (#5381): the same four fields a like or a struggle carries. */
  visibility: EntryVisibilityFields['visibility'];
  is_shareable: boolean;
  public_reach: EntryVisibilityFields['public_reach'];
  secret_level: number | null;
  completed_at: string | null;
  updated_at: string;
}

/**
 * Every goal with its status, the records (completed, inactive) included, and the
 * numbers the page counts them against: `points_used` counts active goals only,
 * `points_total` and `point_limit` are the character's own, after any card.
 */
export interface MyGoalsResponse {
  goals: CharacterGoal[];
  points_used: number;
  points_total: number;
  points_remaining: number;
  /** The most one goal may hold. */
  point_limit: number;
}

/**
 * One active goal in `POST /api/goals/my-goals/update/`. A row with an `id` changes
 * that goal in place (and makes an inactive one active again); a row without one is a
 * new goal; an active goal left out of the list is removed (deleted, or made inactive
 * when it has a record or a journal entry on it). A row that sends none of the four
 * visibility fields keeps the visibility its goal has.
 */
export interface GoalInput extends Partial<EntryVisibilityFields> {
  id?: number | null;
  title: string;
  description: string;
  points: number;
}

/** `POST /api/goals/my-goals/{id}/complete/`: the goals again, with the line the player reads. */
export interface CompleteGoalResponse extends MyGoalsResponse {
  detail: string;
  /** 0 after the month's first completion. */
  xp_awarded: number;
}

export interface GoalJournalEntry {
  id: number;
  goal: number | null;
  goal_title: string | null;
  title: string;
  content: string;
  is_public: boolean;
  xp_awarded: number;
  created_at: string;
}

export interface CreateGoalJournalRequest {
  /** One of the writing character's own goals. */
  goal?: number | null;
  title: string;
  content: string;
  is_public?: boolean;
}
