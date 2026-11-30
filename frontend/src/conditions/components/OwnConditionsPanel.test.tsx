/**
 * "Your conditions" (#3771): what the panel shows after the room changes under its first read.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen } from '@testing-library/react';
import { Provider } from 'react-redux';
import { describe, expect, it, vi } from 'vitest';
import { store } from '@/store/store';
import type { ConditionInstance } from '../api';
import { refreshPlaceState } from '../queries';
import { OwnConditionsPanel } from './OwnConditionsPanel';

vi.mock('../api', () => ({ fetchOwnConditions: vi.fn() }));

import { fetchOwnConditions } from '../api';

const held = {
  id: 1,
  name: 'Pulled Instincts',
  stage_name: 'Uneasy',
  is_negative: true,
  can_break_free: false,
} as ConditionInstance;

describe('OwnConditionsPanel', () => {
  // Regression for #3771. A walk just after the page loaded reused the first read, still
  // running, so its answer from before the walk stood until the next 15 second re-read.
  it('shows what a room change laid while the first read was still running', async () => {
    let answerFirstRead: (conditions: ConditionInstance[]) => void = () => {};
    vi.mocked(fetchOwnConditions)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            answerFirstRead = resolve;
          })
      )
      .mockResolvedValue([held]);
    const queryClient = new QueryClient();
    render(
      <Provider store={store}>
        <QueryClientProvider client={queryClient}>
          <OwnConditionsPanel characterId={7} />
        </QueryClientProvider>
      </Provider>
    );
    await vi.waitFor(() => expect(fetchOwnConditions).toHaveBeenCalledTimes(1));

    act(() => refreshPlaceState(queryClient));
    await act(async () => answerFirstRead([]));

    expect(await screen.findByTestId('own-conditions-panel')).toHaveTextContent(
      'Pulled Instincts · Uneasy'
    );
  });
});
