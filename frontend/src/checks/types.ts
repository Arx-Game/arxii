/**
 * Types for scene check invocation (#3295): the player self-check picker and
 * the GM call-for-check prompt inbox.
 *
 * `DIFFICULTY_BANDS`/`DifficultyBand` are NOT redefined here — reused from
 * `@/gm-adjudication/types`, the single source of truth mirroring
 * `world.scenes.action_constants.DifficultyChoice` (the only bands any check
 * invocation surface accepts — never a free integer).
 */

import type { components } from '@/generated/api';
import type { RollBreakdown } from '@/combat/components/RollBreakdownCard';

export { DIFFICULTY_BANDS } from '@/gm-adjudication/types';
export type { DifficultyBand } from '@/gm-adjudication/types';

/** Player-facing catalog browse row (GET /api/checks/player-check-types/). */
export type PlayerCheckTypeEntry = components['schemas']['CheckType'];

/**
 * One of the requesting player's pending `CheckCall` prompts
 * (GET /api/checks/check-call-targets/ — bare array, `pagination_class = None`).
 *
 * Hand-authored (not `components['schemas']`) — `CheckCallTargetSerializer` is a
 * plain `serializers.Serializer`, not exposed through drf-spectacular's model
 * introspection the way `components['schemas']['CheckType']` is.
 */
export interface CheckCallTargetEntry {
  id: number;
  call_id: number;
  check_type_name: string;
  check_card: CheckCardData;
  // Removed when the prompt card moves to the check card.
  band_label?: string;
  caller_display_name: string;
  scene_id: number | null;
  created_at: string;
}

/** One chance-bearing result of a check card (`CardResult` in `world/checks/display.py`). */
export interface CheckCardOutcome {
  /** `null` while the outcome is hidden; no other field carries its name. */
  label: string | null;
  hidden: boolean;
  can_kill: boolean;
  weight_percent: number;
}

export interface CheckCardResult {
  success_level: number;
  name: string;
  chance_percent: number | null;
  can_kill: boolean;
  outcomes: CheckCardOutcome[];
}

export interface CheckCardModifier {
  label: string;
  size: string;
  direction: 'bonus' | 'penalty' | 'note';
}

/** The check card (`CheckCardSerializer`): what a roll can do before it is made. */
export interface CheckCardData {
  check_name: string;
  difficulty_word: string | null;
  rank_gap: number | null;
  can_kill: boolean;
  /** Best success level first. */
  results: CheckCardResult[];
  modifiers: CheckCardModifier[];
}

/** The public line sent as `check_lines` on every Interaction payload (`CheckLineSerializer`). */
export interface CheckLineData {
  outcome_id: number;
  roller_sheet_id: number;
  check_name: string;
  difficulty_word: string | null;
  rank_gap: number | null;
  success_level: number | null;
  /** Empty when the row stored none. */
  success_level_name: string;
  /** The selected consequence's label, empty when none. */
  outcome_label: string;
  can_kill: boolean;
  is_critical: boolean;
}

export interface CheckWheelOutcome {
  label: string | null;
  hidden: boolean;
  can_kill: boolean;
  weight: number;
}

export interface CheckWheelLevel {
  success_level: number;
  name: string;
  /** Thousandths of the wheel. */
  weight: number;
  can_kill: boolean;
  outcomes: CheckWheelOutcome[];
}

/** The two-level wheel (`roulette_result`). */
export interface CheckWheelPayload {
  title: string;
  roller_name: string;
  roller_sheet_id: number | null;
  check_name: string;
  difficulty_word: string | null;
  rank_gap: number | null;
  /** Best first. */
  levels: CheckWheelLevel[];
  landed_level: number;
  landed_outcome_index: number | null;
  revealed_label: string | null;
  discovery: { name: string; found_by: string } | null;
}

export type RoulettePayload = CheckWheelPayload;

/** GET /api/checks/difficulty-words/ */
export interface GMWord {
  key: string;
  word: string;
  rank_gap: number;
}

/** GET /api/checks/call-preview/ */
export interface CheckCallPreview {
  /** `null` when each roller is measured from their own level. */
  story_level: number | null;
  rollers: {
    sheet_id: number;
    name: string;
    level: number;
    difficulty_word: string | null;
    rank_gap: number | null;
  }[];
}

/** GET /api/checks/consequence-outcomes/<id>/: one roll as its roller reads it. */
export interface CheckOutcomeDetail {
  id: number;
  /** Empty for everyone but the roller and staff. */
  modifiers: CheckCardModifier[];
  roll_breakdown: RollBreakdown | null;
}
