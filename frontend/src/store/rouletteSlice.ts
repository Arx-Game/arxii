import { createSlice, PayloadAction } from '@reduxjs/toolkit';
import type { RoulettePayload } from '@/checks/types';
import type { ExpectedWheel } from '@/checks/wheelExpectation';

/** How many arrived roll ids are kept, so a response that comes late can be told apart. */
const SEEN_LIMIT = 50;

interface RouletteState {
  current: RoulettePayload | null;
  queue: RoulettePayload[];
  skipRequested: boolean;
  /** Whether the open wheel has landed on its result. */
  landed: boolean;
  /** Wheels a response listed whose frames have not arrived yet (#5373). */
  expected: ExpectedWheel[];
  /** The ids of the wheels that have arrived, newest last. */
  seen: string[];
}

const initialState: RouletteState = {
  current: null,
  queue: [],
  skipRequested: false,
  landed: false,
  expected: [],
  seen: [],
};

export const rouletteSlice = createSlice({
  name: 'roulette',
  initialState,
  reducers: {
    enqueueRoulette: (state, action: PayloadAction<RoulettePayload>) => {
      const rollId = action.payload.roll_id;
      if (rollId) {
        // A player with two characters in the room is sent one wheel for each of them.
        if (state.seen.includes(rollId)) return;
        state.expected = state.expected.filter((wheel) => wheel.rollId !== rollId);
        state.seen = [...state.seen, rollId].slice(-SEEN_LIMIT);
      }
      if (!state.current) {
        state.current = action.payload;
      } else {
        state.queue.push(action.payload);
      }
    },
    dismissRoulette: (state) => {
      if (state.queue.length > 0) {
        state.current = state.queue.shift()!;
      } else {
        state.current = null;
      }
      state.skipRequested = false;
      state.landed = false;
    },
    setRouletteLanded: (state, action: PayloadAction<boolean>) => {
      state.landed = action.payload;
    },
    requestSkip: (state) => {
      state.skipRequested = true;
    },
    /** A response listed these wheels; the ones whose frames came first are not waited for. */
    expectWheels: (state, action: PayloadAction<ExpectedWheel[]>) => {
      const known = new Set([...state.seen, ...state.expected.map((wheel) => wheel.rollId)]);
      state.expected.push(...action.payload.filter((wheel) => !known.has(wheel.rollId)));
    },
    /** Stops waiting for wheels whose frames never came. */
    giveUpExpecting: (state, action: PayloadAction<string[]>) => {
      state.expected = state.expected.filter((wheel) => !action.payload.includes(wheel.rollId));
    },
  },
});

export const {
  enqueueRoulette,
  dismissRoulette,
  requestSkip,
  setRouletteLanded,
  expectWheels,
  giveUpExpecting,
} = rouletteSlice.actions;
