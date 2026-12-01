import type { CheckCardData } from '@/checks/types';

/** A check card with two results; a test overrides only the fields it asserts on. */
export function checkCardFixture(overrides: Partial<CheckCardData> = {}): CheckCardData {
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
