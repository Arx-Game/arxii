import { createSlice, PayloadAction } from '@reduxjs/toolkit';
import type { RoulettePayload } from '@/checks/types';

interface RouletteState {
  current: RoulettePayload | null;
  queue: RoulettePayload[];
  skipRequested: boolean;
  /** Whether the open wheel has landed on its result. */
  landed: boolean;
}

const initialState: RouletteState = {
  current: null,
  queue: [],
  skipRequested: false,
  landed: false,
};

export const rouletteSlice = createSlice({
  name: 'roulette',
  initialState,
  reducers: {
    enqueueRoulette: (state, action: PayloadAction<RoulettePayload>) => {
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
  },
});

export const { enqueueRoulette, dismissRoulette, requestSkip, setRouletteLanded } =
  rouletteSlice.actions;
