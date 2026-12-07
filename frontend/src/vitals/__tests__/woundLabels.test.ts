import { describe, expect, it } from 'vitest';
import {
  mostHealable,
  selectedWoundId,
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

// The demo's example in round 3: two major wounds, round 1's minor wound, round 3's minor wound.
const MAJOR_FIRST = wound({ id: 1 });
const MAJOR_SECOND = wound({ id: 2, damage_taken: 41, healable_left: 30 });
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
const ALL = [MAJOR_FIRST, MAJOR_SECOND, MINOR_OLD, MINOR_NOW];

describe('wound row text', () => {
  it('names a major wound without its condition and a minor wound by its round', () => {
    expect(woundName(MAJOR_FIRST)).toBe('Major wound');
    expect(woundName(MINOR_OLD)).toBe('Round 1 injuries');
  });

  it('gives the round and size, and what a heal can still do', () => {
    expect(woundDetail(MINOR_OLD)).toBe('Round 1 · Size 21');
    expect(woundAmount(MINOR_OLD)).toBe('Can still heal 14');
    expect(woundAmount(MINOR_NOW)).toBe('Heals next round');
  });

  it('shows the healable share of the wound as a percent', () => {
    expect(woundHealablePercent(MINOR_OLD)).toBe(67);
    expect(woundHealablePercent(MINOR_NOW)).toBe(0);
  });
});

describe('which wound is shown as picked', () => {
  it('is the healable wound with the most left, as the server mends with none named', () => {
    expect(mostHealable(ALL)?.id).toBe(1);
  });

  it('takes the newest wound when two have the same amount left', () => {
    const tie = [wound({ id: 5, healable_left: 20 }), wound({ id: 9, healable_left: 20 })];
    expect(mostHealable(tie)?.id).toBe(9);
  });

  it('is none when every wound waits for next round', () => {
    expect(mostHealable([MINOR_NOW])).toBeNull();
    expect(selectedWoundId([MINOR_NOW], null, null)).toBeNull();
  });

  it('keeps the healer pick, then the declared wound, then the most healable', () => {
    expect(selectedWoundId(ALL, 3, 2)).toBe(3);
    expect(selectedWoundId(ALL, null, 2)).toBe(2);
    expect(selectedWoundId(ALL, null, null)).toBe(1);
  });

  it('skips a pick that can no longer be named', () => {
    expect(selectedWoundId(ALL, 4, null)).toBe(1);
    expect(selectedWoundId(ALL, 99, 3)).toBe(3);
  });
});
