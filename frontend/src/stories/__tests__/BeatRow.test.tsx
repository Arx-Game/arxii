/**
 * BeatRow Tests — Task 12.1
 *
 * Covers:
 *  - Mark button renders when beat.can_mark=true and beat is unsatisfied gm_marked
 *  - Mark button is hidden when beat.can_mark=false
 *  - Mark button is hidden when beat is already resolved (even if can_mark=true)
 *  - Contribute button renders for aggregate beats with characterSheetId
 *  - Deadline text renders for beats with a deadline
 */

import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import type { ReactNode } from 'react';
import { BeatRow } from '../components/BeatRow';
import { makeBeat } from '@/test/utils/storyFixtures';
import type { Beat } from '../types';

// ---------------------------------------------------------------------------
// Mocks — suppress dialog internals
// ---------------------------------------------------------------------------

vi.mock('../components/MarkBeatDialog', () => ({
  MarkBeatDialog: () => <button data-testid="mark-beat-dialog-trigger">Mark</button>,
}));

vi.mock('../components/ContributeBeatDialog', () => ({
  ContributeBeatDialog: () => (
    <button data-testid="contribute-beat-dialog-trigger">Contribute</button>
  ),
}));

vi.mock('@/boundaries/components/TreasuredSignoffPrompt', () => ({
  TreasuredSignoffPrompt: ({
    beatId,
    tenureId,
    pendingSubjectIds,
  }: {
    beatId: number;
    tenureId: number;
    pendingSubjectIds?: number[];
  }) => (
    <div
      data-testid="treasured-signoff-prompt"
      data-beat-id={beatId}
      data-tenure-id={tenureId}
      data-pending-subject-ids={JSON.stringify(pendingSubjectIds)}
    >
      Sign-off prompt
    </div>
  ),
}));

function testBeat(overrides: Partial<Beat> = {}): Beat {
  return makeBeat({
    episode_title: 'Test Episode',
    chapter_title: 'Test Chapter',
    story_title: 'Test Story',
    internal_description: 'The villain confronts the hero',
    ...overrides,
  });
}

// ---------------------------------------------------------------------------
// Wrapper
// ---------------------------------------------------------------------------

function createWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

// ---------------------------------------------------------------------------
// Fixtures
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('BeatRow — can_mark gating', () => {
  it('renders Mark button when can_mark=true and beat is unsatisfied', () => {
    const beat = testBeat({ can_mark: true });
    render(<BeatRow beat={beat} />, { wrapper: createWrapper() });
    expect(screen.getByTestId('mark-beat-dialog-trigger')).toBeInTheDocument();
  });

  it('hides Mark button when can_mark=false', () => {
    const beat = testBeat();
    render(<BeatRow beat={beat} />, { wrapper: createWrapper() });
    expect(screen.queryByTestId('mark-beat-dialog-trigger')).not.toBeInTheDocument();
  });

  it('hides Mark button when beat is resolved even if can_mark=true', () => {
    const beat = testBeat({ can_mark: true, outcome: 'success' });
    render(<BeatRow beat={beat} />, { wrapper: createWrapper() });
    expect(screen.queryByTestId('mark-beat-dialog-trigger')).not.toBeInTheDocument();
  });

  it('hides Mark button for non-gm_marked beat type even if can_mark=true', () => {
    const beat = testBeat({ can_mark: true, predicate_type: 'aggregate_threshold' });
    render(<BeatRow beat={beat} />, { wrapper: createWrapper() });
    expect(screen.queryByTestId('mark-beat-dialog-trigger')).not.toBeInTheDocument();
  });
});

describe('BeatRow — contribute button visibility', () => {
  it('renders Contribute button for aggregate beat with characterSheetId', () => {
    const beat = testBeat({ predicate_type: 'aggregate_threshold', required_points: 100 });
    render(<BeatRow beat={beat} characterSheetId={42} />, { wrapper: createWrapper() });
    expect(screen.getByTestId('contribute-beat-dialog-trigger')).toBeInTheDocument();
  });

  it('hides Contribute button when characterSheetId is null', () => {
    const beat = testBeat({ predicate_type: 'aggregate_threshold', required_points: 100 });
    render(<BeatRow beat={beat} characterSheetId={null} />, { wrapper: createWrapper() });
    expect(screen.queryByTestId('contribute-beat-dialog-trigger')).not.toBeInTheDocument();
  });
});

describe('BeatRow — deadline display', () => {
  it('shows relative deadline text when deadline is set and beat is unsatisfied', () => {
    const futureDate = new Date(Date.now() + 86400000).toISOString();
    const beat = testBeat({ deadline: futureDate });
    render(<BeatRow beat={beat} />, { wrapper: createWrapper() });
    expect(screen.getByText(/expires/i)).toBeInTheDocument();
  });
});

describe('BeatRow — pending treasured sign-off prompt (#1853)', () => {
  it('renders TreasuredSignoffPrompt with matching pendingSubjectIds when tenureId is set and a beat has pending subjects', () => {
    const beat = testBeat();
    render(<BeatRow beat={beat} tenureId={7} pendingSignoffSubjectIds={[10, 20]} />, {
      wrapper: createWrapper(),
    });
    const prompt = screen.getByTestId('treasured-signoff-prompt');
    expect(prompt).toBeInTheDocument();
    expect(prompt).toHaveAttribute('data-beat-id', String(beat.id));
    expect(prompt).toHaveAttribute('data-tenure-id', '7');
    expect(prompt).toHaveAttribute('data-pending-subject-ids', JSON.stringify([10, 20]));
  });

  it('does not render TreasuredSignoffPrompt when there are no pending subjects for this beat', () => {
    const beat = testBeat();
    render(<BeatRow beat={beat} tenureId={7} pendingSignoffSubjectIds={[]} />, {
      wrapper: createWrapper(),
    });
    expect(screen.queryByTestId('treasured-signoff-prompt')).not.toBeInTheDocument();
  });

  it('does not render TreasuredSignoffPrompt when pendingSignoffSubjectIds is undefined', () => {
    const beat = testBeat();
    render(<BeatRow beat={beat} tenureId={7} />, { wrapper: createWrapper() });
    expect(screen.queryByTestId('treasured-signoff-prompt')).not.toBeInTheDocument();
  });

  it('does not render TreasuredSignoffPrompt when tenureId is not provided, even with pending subjects', () => {
    const beat = testBeat();
    render(<BeatRow beat={beat} pendingSignoffSubjectIds={[10]} />, {
      wrapper: createWrapper(),
    });
    expect(screen.queryByTestId('treasured-signoff-prompt')).not.toBeInTheDocument();
  });
});
