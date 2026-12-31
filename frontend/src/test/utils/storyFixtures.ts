/** The shared `Beat` builder: one step of a story. */

import type { Beat } from '@/stories/types';

/** An unsatisfied beat a GM marks by hand. */
export function makeBeat(overrides: Partial<Beat> = {}): Beat {
  return {
    id: 1,
    episode: 10,
    episode_title: 'The Reckoning',
    chapter_title: 'Act I',
    story_id: 5,
    story_title: 'Who Am I?',
    predicate_type: 'gm_marked',
    outcome: 'unsatisfied',
    visibility: 'hinted',
    internal_description: 'The villain escapes or is captured',
    player_hint: 'Confront the villain',
    order: 1,
    agm_eligible: false,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-04-19T00:00:00Z',
    can_mark: false,
    scenario: null,
    outcomes_unwritten: false,
    opponent_lines: [],
    staged_templates: [],
    ...overrides,
  };
}
