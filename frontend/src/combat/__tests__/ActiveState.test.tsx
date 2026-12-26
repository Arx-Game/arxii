/**
 * Tests for ActiveState rail section.
 *
 * Provides mocked encounter data with clash state.
 */

import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';

import { ActiveState } from '../sections/ActiveState';
import type { EncounterDetail, ClashState } from '../types';
import { makeEncounter, makeOpponent } from '@/test/utils/encounterFixtures';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

function makeClash(overrides: Partial<ClashState> = {}): ClashState {
  return {
    id: 1,
    flavor: 'CLASH',
    status: 'ACTIVE',
    progress: 2,
    meter: {
      label: 'Clash',
      low: -5,
      high: 5,
      value: 2,
      lower_label: 'Opponent wins',
      upper_label: 'You win',
      two_way: true,
    },
    pc_win_threshold: 5,
    npc_win_threshold: -5,
    npc_opponent: 10,
    contributors: [],
    side_favored: 'EVEN',
    ...overrides,
  };
}

function encounterWithOpponent(clashes: ClashState[] = []): EncounterDetail {
  return makeEncounter({ opponents: [makeOpponent({ id: 10 })], clashes });
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('ActiveState', () => {
  it('shows empty message when no clashes', () => {
    render(<ActiveState encounter={encounterWithOpponent([])} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('active-state-empty')).toBeInTheDocument();
  });

  it('renders one card per active clash', () => {
    const clashes = [
      makeClash({ id: 1 }),
      makeClash({ id: 2, flavor: 'WARD', npc_win_threshold: null }),
    ];

    render(<ActiveState encounter={encounterWithOpponent(clashes)} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('clash-card-1')).toBeInTheDocument();
    expect(screen.getByTestId('clash-card-2')).toBeInTheDocument();
  });

  it('shows flavor kind label on each card', () => {
    const clashes = [makeClash({ id: 1, flavor: 'CLASH' })];

    render(<ActiveState encounter={encounterWithOpponent(clashes)} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('clash-kind-1')).toHaveTextContent('Clash');
  });

  it('renders meter with correct width for progress', () => {
    // progress=2, npc=-5, pc=5 → range=10, position=7/10 = 70%
    const clashes = [makeClash({ id: 1, progress: 2, pc_win_threshold: 5, npc_win_threshold: -5 })];

    render(<ActiveState encounter={encounterWithOpponent(clashes)} />, {
      wrapper: createWrapper(),
    });

    const meter = screen.getByTestId('clash-meter-1');
    expect(meter).toHaveStyle({ width: '70%' });
  });

  it('is read-only — renders no Commit or Lend buttons', () => {
    const clashes = [makeClash({ id: 1 })];

    render(<ActiveState encounter={encounterWithOpponent(clashes)} />, {
      wrapper: createWrapper(),
    });

    // Card still renders...
    expect(screen.getByTestId('clash-card-1')).toBeInTheDocument();
    // ...but the action buttons are gone.
    expect(screen.queryByTestId('clash-commit-btn-1')).not.toBeInTheDocument();
    expect(screen.queryByTestId('clash-lend-btn-1')).not.toBeInTheDocument();
    expect(screen.queryByText('Commit')).not.toBeInTheDocument();
    expect(screen.queryByText('Lend')).not.toBeInTheDocument();
    expect(screen.queryByTestId('lend-to-clash-stub')).not.toBeInTheDocument();
  });

  it('shows opponent name on the card', () => {
    const clashes = [makeClash({ id: 1, npc_opponent: 10 })];

    render(<ActiveState encounter={encounterWithOpponent(clashes)} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByText(/Bog Knight/)).toBeInTheDocument();
  });

  it('collapses content when collapsed=true', () => {
    const clashes = [makeClash({ id: 1 })];

    render(<ActiveState encounter={encounterWithOpponent(clashes)} collapsed={true} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('clash-card-1')).not.toBeInTheDocument();
  });
});
