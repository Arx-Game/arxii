import { configureStore } from '@reduxjs/toolkit';
import { gameSlice } from './gameSlice';
import { authSlice } from './authSlice';
import { rouletteSlice, expectWheels, giveUpExpecting } from './rouletteSlice';
import { EXPECTED_WHEEL_GIVE_UP_MS, onWheelsExpected } from '@/checks/wheelExpectation';
import { deepLinkModalSlice } from './deepLinkModalSlice';

export const store = configureStore({
  reducer: {
    game: gameSlice.reducer,
    auth: authSlice.reducer,
    roulette: rouletteSlice.reducer,
    deepLinkModal: deepLinkModalSlice.reducer,
  },
});

// A response that lists wheels holds results back until their frames have arrived and landed.
onWheelsExpected((wheels) => {
  store.dispatch(expectWheels(wheels));
  const ids = wheels.map((wheel) => wheel.rollId);
  setTimeout(() => store.dispatch(giveUpExpecting(ids)), EXPECTED_WHEEL_GIVE_UP_MS);
});

export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
