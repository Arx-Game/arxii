/**
 * Types for scene check invocation (#3295): the player self-check picker and
 * the GM call-for-check prompt inbox.
 */

import type { components } from '@/generated/api';
import type { RollBreakdown } from './RollBreakdown';

/** Player-facing catalog browse row (GET /api/checks/player-check-types/). */
export type PlayerCheckTypeEntry = components['schemas']['CheckType'];

/**
 * One of the requesting player's pending `CheckCall` prompts
 * (GET /api/checks/check-call-targets/ — bare array, `pagination_class = None`).
 */
export type CheckCallTargetEntry = components['schemas']['CheckCallTarget'];

/** One chance-bearing outcome of a check card (`CardOutcomeSerializer`). */
export type CheckCardOutcome = components['schemas']['CardOutcome'];

/** One success level of a check card (`CardResultSerializer`). */
export type CheckCardResult = components['schemas']['CardResult'];

export type CheckCardModifier = components['schemas']['ModifierLine'];

/** The check card (`CheckCardSerializer`): what a roll can do before it is made. */
export type CheckCardData = components['schemas']['CheckCard'];

/**
 * The public line sent as `check_lines` on every Interaction payload (`CheckLineSerializer`).
 * It names the roller by the face the roll was made under, never by character sheet.
 */
export type CheckLineData = components['schemas']['CheckLine'];

export interface CheckWheelOutcome {
  label: string | null;
  hidden: boolean;
  can_kill: boolean;
  weight: number;
  /** Whole percent of its level's lower wheel; the level's outcomes add to 100. */
  percent: number;
}

export interface CheckWheelLevel {
  success_level: number;
  name: string;
  /** Thousandths of the wheel; sizes the slice. */
  weight: number;
  /** Whole percent chance, the card's; the levels add to 100. */
  percent: number;
  can_kill: boolean;
  outcomes: CheckWheelOutcome[];
}

/** The two-level wheel (`roulette_result`). */
export interface CheckWheelPayload {
  title: string;
  roller_name: string;
  /** Names this wheel, so a response that lists it can be matched to its frame. */
  roll_id?: string | null;
  /** The feed row the roll is recorded against, or null when it has none. */
  interaction_id?: number | null;
  /** The face the roll was made under, or null when the roller has none. */
  roller_persona_id: number | null;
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
export type GMWord = components['schemas']['GMWord'];

/** GET /api/checks/call-preview/ */
export type CheckCallPreview = components['schemas']['CheckCallPreview'];

/** GET /api/checks/consequence-outcomes/<id>/: one roll as its roller reads it. */
export interface CheckOutcomeDetail {
  id: number;
  /** Empty for everyone but the roller and staff. */
  modifiers: CheckCardModifier[];
  roll_breakdown: RollBreakdown | null;
}
