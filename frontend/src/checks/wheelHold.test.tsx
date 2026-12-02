import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { store } from '@/store/store';
import {
  dismissRoulette,
  enqueueRoulette,
  expectWheels,
  giveUpExpecting,
  setRouletteLanded,
} from '@/store/rouletteSlice';
import { CheckLine } from './CheckLine';
import type { CheckLineData, CheckWheelPayload } from './types';

vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: vi.fn(),
}));

function makeWheel(overrides: Partial<CheckWheelPayload> = {}): CheckWheelPayload {
  return {
    title: '<Wheel>',
    roller_name: '<Mara>',
    roller_persona_id: 3,
    check_name: '<Check>',
    difficulty_word: null,
    rank_gap: null,
    levels: [
      {
        success_level: 1,
        name: '<Good>',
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
    ...overrides,
  };
}

function makeLine(overrides: Partial<CheckLineData> = {}): CheckLineData {
  return {
    outcome_id: 7,
    roller_persona_id: 3,
    roller_name: '<Mara>',
    check_name: '<Check>',
    difficulty_word: '<Word>',
    rank_gap: -2,
    success_level: 1,
    success_level_name: '<Good>',
    outcome_label: '<Fine>',
    can_kill: true,
    is_critical: false,
    ...overrides,
  };
}

function renderLine(line: CheckLineData, interactionId?: number) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <CheckLine line={line} who="<Mara>" isMine={false} interactionId={interactionId} />
    </QueryClientProvider>
  );
}

describe('a roll held until its wheel lands', () => {
  afterEach(() => {
    act(() => {
      while (store.getState().roulette.current) store.dispatch(dismissRoulette());
    });
  });

  // Regression for #5373.
  it('shows the check and its word but no result while the wheel spins', () => {
    act(() => {
      store.dispatch(enqueueRoulette(makeWheel()));
    });

    renderLine(makeLine());

    expect(screen.getByText('<Check>')).toBeInTheDocument();
    expect(screen.getByTestId('difficulty-word')).toBeInTheDocument();
    expect(screen.queryByText('<Good>')).toBeNull();
    expect(screen.queryByText('<Fine>')).toBeNull();
    expect(screen.queryByText('Can kill')).toBeNull();
  });

  // Regression for #5373.
  it('shows the result once the wheel lands', () => {
    act(() => {
      store.dispatch(enqueueRoulette(makeWheel()));
    });
    renderLine(makeLine());

    act(() => {
      store.dispatch(setRouletteLanded(true));
    });

    expect(screen.getByText('<Good>')).toBeInTheDocument();
    expect(screen.getByText('<Fine>')).toBeInTheDocument();
  });

  // Regression for #5373.
  it('shows the result when the wheel is dismissed without landing', () => {
    act(() => {
      store.dispatch(enqueueRoulette(makeWheel()));
    });
    renderLine(makeLine());

    act(() => {
      store.dispatch(dismissRoulette());
    });

    expect(screen.getByText('<Good>')).toBeInTheDocument();
  });

  // Regression for #5373.
  it('holds a line whose wheel is still queued behind the open one', () => {
    act(() => {
      store.dispatch(enqueueRoulette(makeWheel({ roller_persona_id: 9 })));
      store.dispatch(enqueueRoulette(makeWheel()));
    });

    renderLine(makeLine());

    expect(screen.queryByText('<Good>')).toBeNull();
  });

  it('leaves a roll that no open wheel belongs to alone', () => {
    act(() => {
      store.dispatch(enqueueRoulette(makeWheel({ roller_persona_id: 9 })));
    });

    renderLine(makeLine());

    expect(screen.getByText('<Good>')).toBeInTheDocument();
  });

  // Regression for #5373.
  it('holds only the line on the row the wheel decides, not older lines of the same shape', () => {
    act(() => {
      store.dispatch(enqueueRoulette(makeWheel({ interaction_id: 50 })));
    });

    const older = renderLine(makeLine({ outcome_id: 1 }), 49);
    expect(screen.getByText('<Good>')).toBeInTheDocument();
    older.unmount();

    renderLine(makeLine({ outcome_id: 2 }), 50);
    expect(screen.queryByText('<Good>')).toBeNull();
  });
});

describe('a wheel a response listed before its frame arrived (#5373)', () => {
  afterEach(() => {
    act(() => {
      store.dispatch(giveUpExpecting(store.getState().roulette.expected.map((w) => w.rollId)));
      while (store.getState().roulette.current) store.dispatch(dismissRoulette());
    });
  });

  // Regression for #5373.
  it('holds the line on the row it decides and no other line', () => {
    act(() => {
      store.dispatch(expectWheels([{ rollId: 'r1', interactionId: 50 }]));
    });

    const other = renderLine(makeLine({ outcome_id: 1 }), 49);
    expect(screen.getByText('<Good>')).toBeInTheDocument();
    other.unmount();

    renderLine(makeLine({ outcome_id: 2 }), 50);
    expect(screen.queryByText('<Good>')).toBeNull();
  });

  it('shows the line once the wheel has arrived and landed', () => {
    act(() => {
      store.dispatch(expectWheels([{ rollId: 'r1', interactionId: 50 }]));
    });
    renderLine(makeLine(), 50);
    expect(screen.queryByText('<Good>')).toBeNull();

    act(() => {
      store.dispatch(enqueueRoulette(makeWheel({ roll_id: 'r1', interaction_id: 50 })));
      store.dispatch(setRouletteLanded(true));
    });

    expect(screen.getByText('<Good>')).toBeInTheDocument();
  });
});
