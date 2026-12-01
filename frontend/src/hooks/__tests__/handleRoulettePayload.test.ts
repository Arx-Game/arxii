import { describe, it, expect, vi, beforeEach } from 'vitest';
import { handleRoulettePayload } from '../handleRoulettePayload';
import { enqueueRoulette } from '@/store/rouletteSlice';
import type { AppDispatch } from '@/store/store';
import type { CheckWheelPayload } from '@/checks/types';

vi.mock('@/store/rouletteSlice', () => ({
  enqueueRoulette: vi.fn((payload) => ({ type: 'roulette/enqueueRoulette', payload })),
}));

const payload: CheckWheelPayload = {
  title: '<Sneak past the guard>',
  roller_name: '<Roller>',
  roller_persona_id: 4,
  check_name: '<Stealth>',
  difficulty_word: 'Hard',
  rank_gap: -1,
  levels: [
    {
      success_level: -1,
      name: 'Failure',
      weight: 600,
      percent: 60,
      can_kill: false,
      outcomes: [
        { label: '<Alarm raised>', hidden: false, can_kill: false, weight: 1000, percent: 100 },
      ],
    },
    { success_level: 1, name: 'Success', weight: 400, percent: 40, can_kill: false, outcomes: [] },
  ],
  landed_level: 1,
  landed_outcome_index: null,
  revealed_label: null,
  discovery: null,
};

describe('handleRoulettePayload', () => {
  let mockDispatch: AppDispatch;

  beforeEach(() => {
    vi.clearAllMocks();
    mockDispatch = vi.fn() as unknown as AppDispatch;
  });

  it('dispatches enqueueRoulette with a wheel payload', () => {
    handleRoulettePayload(payload, mockDispatch);

    expect(enqueueRoulette).toHaveBeenCalledWith(payload);
    expect(mockDispatch).toHaveBeenCalledTimes(1);
  });

  it('drops the old shape without throwing', () => {
    const old = { template_name: '<Old>', consequences: [] };

    expect(() => handleRoulettePayload(old, mockDispatch)).not.toThrow();
    expect(mockDispatch).not.toHaveBeenCalled();
  });

  it('drops a wheel that lands on a level it does not hold', () => {
    handleRoulettePayload({ ...payload, landed_level: 9 }, mockDispatch);

    expect(mockDispatch).not.toHaveBeenCalled();
  });
});
