import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '@/evennia_replacements/api';
import { store } from '@/store/store';
import { dismissRoulette, enqueueRoulette, giveUpExpecting } from '@/store/rouletteSlice';
import { anyWheelPending } from './wheelHold';
import { toastAfterWheel } from './toastAfterWheel';
import { EXPECTED_WHEEL_GIVE_UP_MS, WHEELS_HEADER, parseWheelsHeader } from './wheelExpectation';
import type { CheckWheelPayload } from './types';

function wheel(rollId: string): CheckWheelPayload {
  return {
    title: '<Wheel>',
    roll_id: rollId,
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
}

function respondWith(header: string | null) {
  const headers = new Headers();
  if (header !== null) headers.set(WHEELS_HEADER, header);
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, headers }));
}

function clearRoulette() {
  store.dispatch(giveUpExpecting(store.getState().roulette.expected.map((w) => w.rollId)));
  while (store.getState().roulette.current) store.dispatch(dismissRoulette());
}

describe('parseWheelsHeader', () => {
  it('reads each roll id with the row it decides', () => {
    expect(parseWheelsHeader('aaa:,bbb:12')).toEqual([
      { rollId: 'aaa', interactionId: null },
      { rollId: 'bbb', interactionId: 12 },
    ]);
  });

  it('reads no header as no wheels', () => {
    expect(parseWheelsHeader(null)).toEqual([]);
    expect(parseWheelsHeader('')).toEqual([]);
  });
});

describe('a response that lists a wheel (#5373)', () => {
  beforeEach(() => vi.useFakeTimers());

  afterEach(() => {
    clearRoulette();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  // Regression for #5373. The response reached the page before the wheel's frame did.
  it('holds a toast that names the result until the wheel it lists has landed', async () => {
    respondWith('r1:');
    await apiFetch('/api/actions/characters/1/dispatch/', { method: 'POST' });
    const show = vi.fn();

    toastAfterWheel(show);
    expect(show).not.toHaveBeenCalled();

    store.dispatch(enqueueRoulette(wheel('r1')));
    expect(show).not.toHaveBeenCalled();

    store.dispatch(dismissRoulette());
    expect(show).toHaveBeenCalledTimes(1);
  });

  it('does not wait for a wheel whose frame arrived before the response', async () => {
    store.dispatch(enqueueRoulette(wheel('r2')));
    store.dispatch(dismissRoulette());

    respondWith('r2:');
    await apiFetch('/api/actions/characters/1/dispatch/', { method: 'POST' });

    expect(anyWheelPending()).toBe(false);
  });

  it('holds nothing for a response that lists no wheel', async () => {
    respondWith(null);
    await apiFetch('/api/x/');

    expect(anyWheelPending()).toBe(false);
  });

  it('stops waiting for a wheel whose frame never comes', async () => {
    respondWith('r3:');
    await apiFetch('/api/x/', { method: 'POST' });
    expect(anyWheelPending()).toBe(true);

    vi.advanceTimersByTime(EXPECTED_WHEEL_GIVE_UP_MS);

    expect(anyWheelPending()).toBe(false);
  });
});
