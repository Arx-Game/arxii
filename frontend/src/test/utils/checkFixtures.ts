/** Shared builders for a roll: the card before it, the line after it and the wheel between. */

import type { CheckCardData, CheckLineData, CheckWheelPayload } from '@/checks/types';

/** A hard check with one good and one bad result. */
export function makeCheckCard(overrides: Partial<CheckCardData> = {}): CheckCardData {
  return {
    check_name: 'Resist compulsion',
    difficulty_word: 'Hard',
    rank_gap: -1,
    can_kill: false,
    results: [
      { success_level: 1, name: 'Success', chance_percent: 40, can_kill: false, outcomes: [] },
      { success_level: -1, name: 'Failure', chance_percent: 60, can_kill: false, outcomes: [] },
    ],
    modifiers: [],
    ...overrides,
  };
}

/** The line of one successful roll. */
export function makeCheckLine(overrides: Partial<CheckLineData> = {}): CheckLineData {
  return {
    outcome_id: 7,
    roller_persona_id: 3,
    roller_name: '<Mara>',
    check_name: '<Check>',
    difficulty_word: '<Word>',
    rank_gap: -2,
    success_level: 1,
    success_level_name: '<Good>',
    outcome_label: '<Fine>',
    can_kill: false,
    is_critical: false,
    ...overrides,
  };
}

/** A wheel with a single certain level. */
export function makeCheckWheel(overrides: Partial<CheckWheelPayload> = {}): CheckWheelPayload {
  return {
    title: '<Wheel>',
    roller_name: '<Roller>',
    roller_persona_id: 1,
    check_name: '<Check>',
    difficulty_word: null,
    rank_gap: null,
    levels: [
      {
        success_level: 1,
        name: '<Good>',
        weight: 1000,
        percent: 100,
        can_kill: false,
        outcomes: [],
      },
    ],
    landed_level: 1,
    landed_outcome_index: null,
    revealed_label: null,
    discovery: null,
    ...overrides,
  };
}
