/**
 * The shared `PlayerAction` builder and the refs its actions dispatch by.
 *
 * Every test that needs an action the player can take starts from `makePlayerAction` and
 * names only the fields it is about. Do not write the object out in a test file: a field the
 * server adds would then have to be added to every copy (#5682).
 */

import type { ActionRef, PlayerAction } from '@/scenes/actionTypes';

/** The reference an action dispatches by; every id is empty until a test names one. */
export function makeActionRef(overrides: Partial<ActionRef> = {}): ActionRef {
  return {
    backend: 'registry',
    challenge_instance_id: null,
    approach_id: null,
    technique_id: null,
    registry_key: null,
    ...overrides,
  };
}

/** An action that is ready to use; its ref names the same backend as the action. */
export function makePlayerAction(overrides: Partial<PlayerAction> = {}): PlayerAction {
  const { backend = 'registry' } = overrides;
  return {
    backend,
    display_name: 'Test action',
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 1, name: 'Standard' },
    action_template: null,
    ref: makeActionRef({ backend, registry_key: backend === 'registry' ? 'test_action' : null }),
    target_spec: null,
    enhancements: [],
    ...overrides,
  };
}

/** A `move_to_position` action to `positionId`. */
export function makeMoveAction(
  positionId: number,
  overrides: Partial<PlayerAction> = {}
): PlayerAction {
  return makePlayerAction({
    display_name: `Move to Position ${positionId}`,
    ref: makeActionRef({ registry_key: 'move_to_position', position_id: positionId }),
    ...overrides,
  });
}

/** A `gm_place_in_position` action to `positionId` (#3385). */
export function makeGMPlaceAction(positionId: number): PlayerAction {
  return makePlayerAction({
    display_name: `Place in position: ${positionId}`,
    ref: makeActionRef({ registry_key: 'gm_place_in_position', position_id: positionId }),
  });
}
