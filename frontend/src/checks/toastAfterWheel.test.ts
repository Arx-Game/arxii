import { afterEach, describe, expect, it, vi } from 'vitest';
import { store } from '@/store/store';
import { dismissRoulette, enqueueRoulette, setRouletteLanded } from '@/store/rouletteSlice';
import { toastAfterWheel } from './toastAfterWheel';
import type { CheckWheelPayload } from './types';

const WHEEL: CheckWheelPayload = {
  title: '<Wheel>',
  roller_name: '<Roller>',
  roller_persona_id: 1,
  check_name: '<Check>',
  difficulty_word: null,
  rank_gap: null,
  levels: [
    {
      success_level: 1,
      name: 'Success',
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
};

describe('toastAfterWheel', () => {
  afterEach(() => {
    while (store.getState().roulette.current) store.dispatch(dismissRoulette());
  });

  it('shows at once when no wheel is open', () => {
    const show = vi.fn();

    toastAfterWheel(show);

    expect(show).toHaveBeenCalledTimes(1);
  });

  it('holds while a wheel spins and shows once, when it lands', () => {
    const show = vi.fn();
    store.dispatch(enqueueRoulette(WHEEL));

    toastAfterWheel(show);
    expect(show).not.toHaveBeenCalled();

    store.dispatch(setRouletteLanded(true));
    expect(show).toHaveBeenCalledTimes(1);

    store.dispatch(dismissRoulette());
    expect(show).toHaveBeenCalledTimes(1);
  });

  it('shows when the wheel is dismissed without landing', () => {
    const show = vi.fn();
    store.dispatch(enqueueRoulette(WHEEL));

    toastAfterWheel(show);
    store.dispatch(dismissRoulette());

    expect(show).toHaveBeenCalledTimes(1);
  });
});
