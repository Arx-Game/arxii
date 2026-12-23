import { hopsLeftLine, isMoveAction } from './roundActionHelpers';
import type { PlayerAction } from '@/scenes/actionTypes';
import { makeActionRef, makePlayerAction } from '@/test/utils/playerActionFixtures';

function entry(registryKey: string, description: string, met = true): PlayerAction {
  return makePlayerAction({
    display_name: registryKey,
    description,
    prerequisite_met: met,
    ref: makeActionRef({ registry_key: registryKey, position_id: null }),
  });
}

describe('isMoveAction (#4663)', () => {
  it('counts blocked crossing actions marked by the server, regardless of backend', () => {
    const blocked = {
      ...entry('challenge', ''),
      backend: 'challenge' as const,
      is_movement: true,
      ref: { ...entry('challenge', '').ref, backend: 'challenge', registry_key: null },
    };
    expect(isMoveAction(blocked)).toBe(true);
  });

  it('counts a step, a take-off, a landing and a pass roll as moves', () => {
    for (const key of [
      'move_to_position',
      'take_flight',
      'land',
      'pass_held_ground',
      'perform_stunt',
    ]) {
      expect(isMoveAction(entry(key, ''))).toBe(true);
    }
    expect(isMoveAction(entry('take_position', ''))).toBe(false);
    expect(isMoveAction(entry('set_the_stage', ''))).toBe(false);
  });
});

describe('hopsLeftLine (#4663)', () => {
  it('reads the hops line past a held place note on the first move', () => {
    const actions = [
      entry('move_to_position', "Held by Bandit: you'd stop there."),
      entry('pass_held_ground', 'Slip past'),
      entry('move_to_position', '2 hops left this round.'),
    ];
    expect(hopsLeftLine(actions)).toBe('2 hops left this round.');
  });

  it('is null when every move is refused or no move carries the line', () => {
    expect(hopsLeftLine([entry('move_to_position', '1 hop left this round.', false)])).toBeNull();
    expect(hopsLeftLine([entry('move_to_position', 'A cobbled yard.')])).toBeNull();
  });
});
