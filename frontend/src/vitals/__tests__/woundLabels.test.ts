import { describe, expect, it } from 'vitest';
import {
  woundAmount,
  woundDetail,
  woundHealablePercent,
  woundName,
  type WoundSummary,
} from '../woundLabels';

function wound(overrides: Partial<WoundSummary> & { id: number }): WoundSummary {
  return {
    kind: 'major',
    created_round: 2,
    damage_taken: 45,
    healable_left: 33,
    heals_next_round: false,
    ...overrides,
  };
}

const MAJOR = wound({ id: 1 });
const MINOR_OLD = wound({
  id: 3,
  kind: 'minor',
  created_round: 1,
  damage_taken: 21,
  healable_left: 14,
});
const MINOR_NOW = wound({
  id: 4,
  kind: 'minor',
  created_round: 3,
  damage_taken: 8,
  healable_left: 0,
  heals_next_round: true,
});

// The strings a player reads on a wound row.
describe('wound row text', () => {
  it('names a major wound without its condition and a minor wound by its round', () => {
    expect(woundName(MAJOR)).toBe('Major wound');
    expect(woundName(MINOR_OLD)).toBe('Round 1 injuries');
  });

  it('gives the round and size, and what a heal can still do', () => {
    expect(woundDetail(MINOR_OLD)).toBe('Size 21 in round 1');
    expect(woundAmount(MINOR_OLD)).toBe('14');
    expect(woundAmount(MINOR_NOW)).toBe('Heals next round');
  });
});

describe('wound bar', () => {
  it('Regression for #5436: a wound still filling draws an empty bar, whatever share the server reports', () => {
    const filling = wound({
      id: 5,
      kind: 'minor',
      created_round: 3,
      damage_taken: 8,
      healable_left: 6,
      heals_next_round: true,
    });
    expect(woundHealablePercent(filling)).toBe(0);
    expect(woundHealablePercent(MINOR_OLD)).toBe(67);
  });
});
