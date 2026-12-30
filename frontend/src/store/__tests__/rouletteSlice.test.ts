import { describe, it, expect } from 'vitest';
import {
  rouletteSlice,
  enqueueRoulette,
  dismissRoulette,
  requestSkip,
  expectWheels,
  giveUpExpecting,
} from '../rouletteSlice';
import type { RoulettePayload } from '@/checks/types';
import { makeCheckWheel } from '@/test/utils/checkFixtures';

const reducer = rouletteSlice.reducer;

const createPayload = (name: string = 'Test Attack'): RoulettePayload =>
  makeCheckWheel({
    title: name,
    levels: [
      {
        success_level: -1,
        name: 'Failure',
        weight: 600,
        percent: 60,
        can_kill: false,
        outcomes: [],
      },
      {
        success_level: 1,
        name: 'Success',
        weight: 400,
        percent: 40,
        can_kill: false,
        outcomes: [],
      },
    ],
  });

describe('rouletteSlice', () => {
  describe('initial state', () => {
    it('starts with no active roulette', () => {
      const state = reducer(undefined, { type: 'unknown' });

      expect(state.current).toBeNull();
      expect(state.queue).toEqual([]);
      expect(state.skipRequested).toBe(false);
    });
  });

  describe('enqueueRoulette', () => {
    it('sets current when nothing is active', () => {
      const payload = createPayload();

      const state = reducer(undefined, enqueueRoulette(payload));

      expect(state.current).toEqual(payload);
      expect(state.queue).toEqual([]);
    });

    it('queues when another roulette is active', () => {
      const first = createPayload('First');
      const second = createPayload('Second');
      const stateAfterFirst = reducer(undefined, enqueueRoulette(first));

      const state = reducer(stateAfterFirst, enqueueRoulette(second));

      expect(state.current).toEqual(first);
      expect(state.queue).toEqual([second]);
    });

    it('queues multiple payloads in order', () => {
      let state = reducer(undefined, enqueueRoulette(createPayload('First')));
      state = reducer(state, enqueueRoulette(createPayload('Second')));
      state = reducer(state, enqueueRoulette(createPayload('Third')));

      expect(state.queue).toHaveLength(2);
      expect(state.queue[0].title).toBe('Second');
      expect(state.queue[1].title).toBe('Third');
    });
  });

  // Regression for #6115: a player with two characters in the room saw each wheel twice.
  it('drops a wheel that has already arrived, open or dismissed', () => {
    const wheel = { ...createPayload(), roll_id: 'roll-1' };
    let state = reducer(undefined, enqueueRoulette(wheel));
    state = reducer(state, enqueueRoulette(wheel));
    expect(state.queue).toEqual([]);

    state = reducer(state, dismissRoulette());
    state = reducer(state, enqueueRoulette(wheel));
    expect(state.current).toBeNull();
  });

  describe('dismissRoulette', () => {
    it('clears current when queue is empty', () => {
      const state = reducer(undefined, enqueueRoulette(createPayload()));

      const dismissed = reducer(state, dismissRoulette());

      expect(dismissed.current).toBeNull();
      expect(dismissed.queue).toEqual([]);
    });

    it('promotes next queued item to current', () => {
      let state = reducer(undefined, enqueueRoulette(createPayload('First')));
      state = reducer(state, enqueueRoulette(createPayload('Second')));
      state = reducer(state, enqueueRoulette(createPayload('Third')));

      const dismissed = reducer(state, dismissRoulette());

      expect(dismissed.current?.title).toBe('Second');
      expect(dismissed.queue).toHaveLength(1);
      expect(dismissed.queue[0].title).toBe('Third');
    });

    it('resets skipRequested on dismiss', () => {
      let state = reducer(undefined, enqueueRoulette(createPayload()));
      state = reducer(state, requestSkip());
      expect(state.skipRequested).toBe(true);

      const dismissed = reducer(state, dismissRoulette());

      expect(dismissed.skipRequested).toBe(false);
    });

    it('does nothing when no current', () => {
      const state = reducer(undefined, dismissRoulette());

      expect(state.current).toBeNull();
      expect(state.queue).toEqual([]);
    });
  });

  describe('requestSkip', () => {
    it('sets skipRequested to true', () => {
      const state = reducer(undefined, enqueueRoulette(createPayload()));

      const skipped = reducer(state, requestSkip());

      expect(skipped.skipRequested).toBe(true);
    });
  });

  describe('wheels a response listed (#5373)', () => {
    it('waits for a listed wheel until its frame arrives', () => {
      const listed = reducer(undefined, expectWheels([{ rollId: 'r1', interactionId: 4 }]));
      expect(listed.expected).toEqual([{ rollId: 'r1', interactionId: 4 }]);

      const arrived = reducer(listed, enqueueRoulette({ ...createPayload(), roll_id: 'r1' }));
      expect(arrived.expected).toEqual([]);
    });

    it('does not wait for a wheel whose frame already arrived', () => {
      const arrived = reducer(undefined, enqueueRoulette({ ...createPayload(), roll_id: 'r1' }));

      const listed = reducer(arrived, expectWheels([{ rollId: 'r1', interactionId: null }]));

      expect(listed.expected).toEqual([]);
    });

    it('lists a wheel once however many responses name it', () => {
      const wheel = { rollId: 'r1', interactionId: null };
      const once = reducer(undefined, expectWheels([wheel]));

      expect(reducer(once, expectWheels([wheel])).expected).toHaveLength(1);
    });

    it('stops waiting for a wheel it gives up on', () => {
      const listed = reducer(undefined, expectWheels([{ rollId: 'r1', interactionId: null }]));

      expect(reducer(listed, giveUpExpecting(['r1'])).expected).toEqual([]);
    });
  });
});
