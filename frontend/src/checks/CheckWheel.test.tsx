import { act, fireEvent, render, screen } from '@testing-library/react';
import { configureStore } from '@reduxjs/toolkit';
import { Provider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_PLAY_PREFERENCES, savePlayPreferences } from '@/game/playPreferences';
import { authSlice } from '@/store/authSlice';
import { enqueueRoulette, rouletteSlice } from '@/store/rouletteSlice';
import { CheckWheel } from './CheckWheel';
import type { CheckWheelPayload } from './types';

const mockViewerPersonaIds = vi.fn<() => ReadonlySet<number>>();
vi.mock('./useViewerPersonaIds', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./useViewerPersonaIds')>()),
  useViewerPersonaIds: () => mockViewerPersonaIds(),
}));

const LEVEL_SPIN_MS = 6000;
const OUTCOME_SPIN_MS = 4000;

function wheel(overrides: Partial<CheckWheelPayload> = {}): CheckWheelPayload {
  return {
    title: '<A cast gone wrong>',
    roller_name: '<Mara>',
    roller_persona_id: 7,
    check_name: '<Control>',
    difficulty_word: 'Daunting',
    rank_gap: -3,
    levels: [
      {
        success_level: 1,
        name: 'Success',
        weight: 400,
        can_kill: false,
        outcomes: [{ label: '<The cast holds>', hidden: false, can_kill: false, weight: 1000 }],
      },
      {
        success_level: -1,
        name: 'Failure',
        weight: 600,
        can_kill: false,
        outcomes: [
          { label: '<Knocked down>', hidden: false, can_kill: false, weight: 500 },
          { label: '<Burned>', hidden: false, can_kill: false, weight: 300 },
          { label: null, hidden: true, can_kill: false, weight: 200 },
        ],
      },
    ],
    landed_level: 1,
    landed_outcome_index: 0,
    revealed_label: null,
    discovery: null,
    ...overrides,
  };
}

function renderWheels(...payloads: CheckWheelPayload[]) {
  const store = configureStore({
    reducer: { roulette: rouletteSlice.reducer, auth: authSlice.reducer },
  });
  payloads.forEach((payload) => store.dispatch(enqueueRoulette(payload)));
  render(
    <Provider store={store}>
      <CheckWheel />
    </Provider>
  );
}

function advance(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe('CheckWheel', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    mockViewerPersonaIds.mockReturnValue(new Set([99]));
  });

  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it('names every outcome of every level and shows a hidden one as a question mark', () => {
    renderWheels(
      wheel({ landed_level: -1, landed_outcome_index: 2, revealed_label: '<Glass in the blood>' })
    );

    expect(screen.getByText('<The cast holds>')).toBeInTheDocument();
    expect(screen.getByText('<Knocked down>')).toBeInTheDocument();
    expect(screen.getByText('<Burned>')).toBeInTheDocument();
    expect(screen.getByText('?')).toBeInTheDocument();
    expect(screen.queryByText('<Glass in the blood>')).not.toBeInTheDocument();
    expect(screen.getByText('<Control>')).toBeInTheDocument();
    expect(screen.getByTestId('difficulty-word')).toHaveTextContent('Daunting');
  });

  it('ends on the result with no second wheel when the landed level has one outcome', () => {
    renderWheels(wheel());

    expect(screen.queryByTestId('check-wheel-result')).not.toBeInTheDocument();
    advance(LEVEL_SPIN_MS);

    expect(screen.getByTestId('check-wheel-result')).toHaveTextContent('Success');
    expect(screen.getByTestId('check-wheel-result')).toHaveTextContent('<The cast holds>');
    expect(screen.queryByTestId('check-wheel-outcome-disc')).not.toBeInTheDocument();
    expect(screen.getAllByTestId('wheel-level-row')[0]).toHaveAttribute('data-hit', 'true');
  });

  it('spins a second wheel among the outcomes of a level that has several', () => {
    renderWheels(wheel({ landed_level: -1, landed_outcome_index: 1 }));

    advance(LEVEL_SPIN_MS);
    expect(screen.getByTestId('check-wheel-outcome-disc')).toBeInTheDocument();
    expect(screen.queryByTestId('check-wheel-result')).not.toBeInTheDocument();

    advance(OUTCOME_SPIN_MS);
    expect(screen.getByTestId('check-wheel-result')).toHaveTextContent('Failure');
    expect(screen.getByTestId('check-wheel-result')).toHaveTextContent('<Burned>');
  });

  it('turns a hidden landed outcome over and shows the discovery', () => {
    renderWheels(
      wheel({
        landed_level: -1,
        landed_outcome_index: 2,
        revealed_label: '<Glass in the blood>',
        discovery: { name: '<Glass in the blood>', found_by: '<Mara>' },
      })
    );

    advance(LEVEL_SPIN_MS);
    advance(OUTCOME_SPIN_MS);

    expect(screen.getByTestId('check-wheel-result')).toHaveTextContent('<Glass in the blood>');
    expect(screen.queryByText('?')).not.toBeInTheDocument();
    expect(screen.getByText('Discovery · <Glass in the blood>')).toBeInTheDocument();
    expect(screen.getByText('First found by <Mara>')).toBeInTheDocument();
  });

  it('opens another roller landed when the wheel animation is off', () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, wheelAnimation: false });
    renderWheels(wheel({ landed_level: -1, landed_outcome_index: 1 }));

    expect(screen.getByTestId('check-wheel-outcome-disc')).toBeInTheDocument();
    expect(screen.getByTestId('check-wheel-result')).toHaveTextContent('<Burned>');
  });

  it('still spins the viewer own wheel when a level can kill', () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, wheelAnimation: false });
    mockViewerPersonaIds.mockReturnValue(new Set([7]));
    const base = wheel();
    renderWheels(
      wheel({
        levels: base.levels.map((level) => ({ ...level, can_kill: level.success_level === -1 })),
      })
    );

    expect(screen.getByText('Can kill')).toBeInTheDocument();
    expect(screen.queryByTestId('check-wheel-result')).not.toBeInTheDocument();
    advance(LEVEL_SPIN_MS);
    expect(screen.getByTestId('check-wheel-result')).toBeInTheDocument();
  });

  it('opens the next queued wheel after the first is dismissed', () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, wheelAnimation: false });
    renderWheels(wheel({ title: '<First>' }), wheel({ title: '<Second>' }));

    expect(screen.getByText('<Mara> · <First>')).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

    expect(screen.getByText('<Mara> · <Second>')).toBeInTheDocument();
    expect(screen.queryByText('<Mara> · <First>')).not.toBeInTheDocument();
  });
});
