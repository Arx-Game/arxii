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

export type GoalHorizon = 'short_term' | 'long_term';

/** Mirrors `world.goals.constants.GoalStatus`. Only active goals count toward goal points. */
export type GoalStatus = 'active' | 'inactive' | 'completed' | 'failed' | 'abandoned';

export interface CharacterGoal {
  id: number;
  title: string;
  description: string;
  /** Short term or long term, numbered within the horizon (#3621). */
  horizon: GoalHorizon;
  ordinal: number;
  points: number;
  status: GoalStatus;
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
 * new goal; an active goal left out of the list is removed.
 */
export interface GoalInput {
  id?: number | null;
  title: string;
  description: string;
  points: number;
  horizon: GoalHorizon;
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
