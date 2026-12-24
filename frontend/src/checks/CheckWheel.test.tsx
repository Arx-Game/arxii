import { act, fireEvent, render, screen, within } from '@testing-library/react';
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
        percent: 40,
        can_kill: false,
        outcomes: [
          { label: '<The cast holds>', hidden: false, can_kill: false, weight: 1000, percent: 100 },
        ],
      },
      {
        success_level: -1,
        name: 'Failure',
        weight: 600,
        percent: 60,
        can_kill: false,
        outcomes: [
          { label: '<Knocked down>', hidden: false, can_kill: false, weight: 500, percent: 50 },
          { label: '<Burned>', hidden: false, can_kill: false, weight: 300, percent: 30 },
          { label: null, hidden: true, can_kill: false, weight: 200, percent: 20 },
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
    expect(screen.getByTestId('check-wheel-discovery')).toHaveTextContent(
      'Discovery <Glass in the blood>'
    );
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

  it('reads each percentage off the payload and never rounds the weights itself', () => {
    const base = wheel({ landed_level: -1, landed_outcome_index: 1 });
    renderWheels(
      wheel({
        landed_level: -1,
        landed_outcome_index: 1,
        levels: [
          { ...base.levels[0], weight: 333, percent: 34 },
          {
            ...base.levels[1],
            weight: 333,
            percent: 33,
            outcomes: base.levels[1].outcomes.map((outcome, index) => ({
              ...outcome,
              weight: 100,
              percent: [34, 33, 33][index],
            })),
          },
          {
            success_level: 2,
            name: 'Critical Success',
            weight: 334,
            percent: 33,
            can_kill: false,
            outcomes: [],
          },
        ],
      })
    );

    expect(screen.getAllByTestId('level-percent').map((node) => node.textContent)).toEqual([
      '34%',
      '33%',
      '33%',
    ]);
    advance(LEVEL_SPIN_MS);
    expect(
      within(screen.getByTestId('check-wheel-outcomes'))
        .getAllByText(/%$/)
        .map((node) => node.textContent)
    ).toEqual(['34%', '33%', '33%']);
  });

  it('shows a level that can kill at no chance', () => {
    const base = wheel();
    renderWheels(
      wheel({
        levels: [
          ...base.levels,
          {
            success_level: -2,
            name: 'Critical Failure',
            weight: 0,
            percent: 0,
            can_kill: true,
            outcomes: [
              { label: '<Death>', hidden: false, can_kill: true, weight: 1, percent: 100 },
            ],
          },
        ],
      })
    );

    const rows = screen.getAllByTestId('wheel-level-row');
    expect(rows[2]).toHaveTextContent('Critical Failure');
    expect(rows[2]).toHaveTextContent('Can kill');
    expect(rows[2]).toHaveTextContent('0%');
  });

  // Regression for #5373.
  it('keeps a result name and its Can kill mark on one line', () => {
    const base = wheel();
    renderWheels(
      wheel({
        levels: [
          ...base.levels,
          {
            success_level: -2,
            name: 'Critical Failure',
            weight: 0,
            percent: 0,
            can_kill: true,
            outcomes: [],
          },
        ],
      })
    );

    const name = screen.getByText('Critical Failure');
    expect(name.closest('.whitespace-nowrap')).toHaveTextContent('Can kill');
  });

  describe('a roller whose own wheel can kill', () => {
    function ownLethalWheel() {
      mockViewerPersonaIds.mockReturnValue(new Set([7]));
      const base = wheel();
      renderWheels(
        wheel({
          levels: base.levels.map((level) => ({ ...level, can_kill: level.success_level === -1 })),
        })
      );
    }

    it('is offered no skip', () => {
      ownLethalWheel();

      expect(screen.queryByText('Click to skip')).not.toBeInTheDocument();
    });

    it('keeps spinning when clicked or when Escape is pressed', () => {
      ownLethalWheel();

      fireEvent.click(screen.getByRole('dialog'));
      fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

      expect(screen.queryByTestId('check-wheel-result')).not.toBeInTheDocument();
      advance(LEVEL_SPIN_MS);
      expect(screen.getByTestId('check-wheel-result')).toBeInTheDocument();
    });

    it('still lets another viewer skip the same wheel', () => {
      mockViewerPersonaIds.mockReturnValue(new Set([99]));
      const base = wheel();
      renderWheels(
        wheel({
          levels: base.levels.map((level) => ({ ...level, can_kill: level.success_level === -1 })),
        })
      );

      fireEvent.click(screen.getByRole('dialog'));

      expect(screen.getByTestId('check-wheel-result')).toBeInTheDocument();
    });
  });

  it('does not open another roller wheel when other people rolls are switched off', () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, showOthersRolls: false });
    renderWheels(wheel({ title: '<Theirs>', roller_persona_id: 8 }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('opens the next wheel that is the viewer own after dropping a hidden one', () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, showOthersRolls: false });
    mockViewerPersonaIds.mockReturnValue(new Set([7]));
    renderWheels(
      wheel({ title: '<Theirs>', roller_persona_id: 8 }),
      wheel({ title: '<Mine>', roller_persona_id: 7 })
    );

    expect(screen.getByRole('heading', { name: '<Mara> <Mine>' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '<Mara> <Theirs>' })).not.toBeInTheDocument();
  });

  it('opens the next queued wheel after the first is dismissed', () => {
    savePlayPreferences({ ...DEFAULT_PLAY_PREFERENCES, wheelAnimation: false });
    renderWheels(wheel({ title: '<First>' }), wheel({ title: '<Second>' }));

    expect(screen.getByRole('heading', { name: '<Mara> <First>' })).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

    expect(screen.getByRole('heading', { name: '<Mara> <Second>' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: '<Mara> <First>' })).not.toBeInTheDocument();
  });
});
