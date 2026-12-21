/**
 * "Your conditions" (#3771): what the panel shows after the room changes under its first read.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { describe, expect, it, vi } from 'vitest';
import { store } from '@/store/store';
import type { ConditionInstance } from '../api';
import { refreshPlaceState } from '../queries';
import { OwnConditionsPanel } from './OwnConditionsPanel';

vi.mock('../api', () => ({ fetchOwnConditions: vi.fn(), fetchConditionInstance: vi.fn() }));

import { fetchConditionInstance, fetchOwnConditions } from '../api';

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

  // #5560: the row opens the condition box, which shows the condition's long description.
  it('opens the condition box with its description when the row is clicked', async () => {
    const described = {
      ...held,
      description: 'A place is pulling at her instincts. Checks of the will are harder.',
      severity: 3,
      severity_scale: 10,
      stacks: 1,
      meter: null,
    } as ConditionInstance;
    vi.mocked(fetchOwnConditions).mockReset().mockResolvedValue([described]);
    vi.mocked(fetchConditionInstance).mockResolvedValue(described);
    render(
      <Provider store={store}>
        <QueryClientProvider client={new QueryClient()}>
          <OwnConditionsPanel characterId={7} />
        </QueryClientProvider>
      </Provider>
    );

    expect(screen.queryByTestId('condition-modal-body')).not.toBeInTheDocument();
    await userEvent.click(await screen.findByTestId('condition-detail-1'));

    expect(await screen.findByTestId('condition-modal-body')).toHaveTextContent(
      'A place is pulling at her instincts. Checks of the will are harder.'
    );
    expect(screen.getByTestId('condition-modal-stage')).toHaveTextContent('Stage: Uneasy');
    expect(fetchConditionInstance).toHaveBeenCalledWith(1);
  });

  // #5560: found in the browser pass. The box kept its first answer for 30 seconds, so a
  // player who rose a stage and opened the box again read the stage she had left.
  it('reads the condition again each time the box is opened', async () => {
    const first = {
      ...held,
      description: 'A place is pulling at her instincts.',
      severity: 3,
      severity_scale: 10,
      stacks: 1,
      meter: null,
    } as ConditionInstance;
    vi.mocked(fetchOwnConditions).mockReset().mockResolvedValue([first]);
    vi.mocked(fetchConditionInstance)
      .mockReset()
      .mockResolvedValueOnce(first)
      .mockResolvedValue({ ...first, stage_name: 'Shaken' });
    render(
      <Provider store={store}>
        <QueryClientProvider client={new QueryClient()}>
          <OwnConditionsPanel characterId={7} />
        </QueryClientProvider>
      </Provider>
    );

    await userEvent.click(await screen.findByTestId('condition-detail-1'));
    expect(await screen.findByTestId('condition-modal-stage')).toHaveTextContent('Stage: Uneasy');
    await userEvent.keyboard('{Escape}');
    await vi.waitFor(() =>
      expect(screen.queryByTestId('condition-modal-stage')).not.toBeInTheDocument()
    );

    await userEvent.click(screen.getByTestId('condition-detail-1'));
    await vi.waitFor(() =>
      expect(screen.getByTestId('condition-modal-stage')).toHaveTextContent('Stage: Shaken')
    );
  });
  // #5614: a feeling she carries shows its depth and her reason, and Calm rolls on herself.
  it('shows a feeling with its depth and her reason and offers Calm', async () => {
    const feeling = {
      ...held,
      id: 4,
      name: 'Seething',
      condition_name: 'Seething',
      stage_name: null,
      severity: 2,
      max_stacks: 3,
      is_feeling: true,
      feeling_reason: 'The laugh again.',
      can_calm: true,
    } as ConditionInstance;
    vi.mocked(fetchOwnConditions).mockReset().mockResolvedValue([feeling]);
    render(
      <Provider store={store}>
        <QueryClientProvider client={new QueryClient()}>
          <OwnConditionsPanel characterId={7} />
        </QueryClientProvider>
      </Provider>
    );

    expect(await screen.findByTestId('condition-detail-4')).toHaveTextContent(
      'Seething · Depth 2 of 3'
    );
    expect(screen.getByTestId('feeling-reason-4')).toHaveTextContent('The laugh again.');
    expect(screen.getByTestId('calm-4')).toHaveTextContent('Calm');
    expect(screen.queryByTestId('break-free-4')).not.toBeInTheDocument();
  });
});
