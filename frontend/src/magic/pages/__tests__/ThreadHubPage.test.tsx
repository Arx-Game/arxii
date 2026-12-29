import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { Thread } from '../../types';

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

const mockNavigate = vi.fn();

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('@/magic/queries', () => ({
  useThreads: vi.fn(),
  useThreadHubSummary: vi.fn(),
  useCharacterResonances: vi.fn(),
  useWeaveThread: vi.fn(),
}));

vi.mock('@/magic/components/threads/WeaveThreadWizard', () => ({
  WeaveThreadWizard: () => null,
}));

// ThreadHubPage resolves the active character via Redux + roster (matches
// WardrobePage's pattern). Stub both so the component renders without a
// real Redux Provider or roster fetch.
vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn(() => null),
}));

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({ data: [] })),
}));

import * as magicQueries from '@/magic/queries';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { useAppSelector } from '@/store/hooks';
import { ThreadHubPage } from '../ThreadHubPage';
import {
  makeCharacterResonance,
  makeThread,
  makeThreadHubSummary,
} from '@/test/utils/threadFixtures';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

const cappedThread = (overrides: Partial<Thread> = {}): Thread =>
  makeThread({
    name: 'Thread Alpha',
    level: 20,
    developed_points: 40,
    level_cap: 10,
    anchor_cap: 20,
    effective_cap: 10,
    ...overrides,
  });

type UseQueryReturn<T> = {
  data: T | undefined;
  isLoading: boolean;
  isError: boolean;
  error: null;
};

function makeQueryResult<T>(data: T | undefined, loading = false): UseQueryReturn<T> {
  return { data, isLoading: loading, isError: false, error: null };
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  mockNavigate.mockReset();

  vi.mocked(useAppSelector).mockReturnValue(1);
  vi.mocked(useMyRosterEntriesQuery).mockReturnValue({
    data: [{ id: 1, name: 'Ysmay', character_id: 768 }],
  } as unknown as ReturnType<typeof useMyRosterEntriesQuery>);

  vi.mocked(magicQueries.useThreads).mockReturnValue(
    makeQueryResult({ count: 0, next: null, previous: null, results: [] }) as ReturnType<
      typeof magicQueries.useThreads
    >
  );
  vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
    makeQueryResult(makeThreadHubSummary()) as ReturnType<typeof magicQueries.useThreadHubSummary>
  );
  vi.mocked(magicQueries.useWeaveThread).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
    isSuccess: false,
  } as unknown as ReturnType<typeof magicQueries.useWeaveThread>);
  vi.mocked(magicQueries.useCharacterResonances).mockReturnValue(
    makeQueryResult([]) as ReturnType<typeof magicQueries.useCharacterResonances>
  );
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('ThreadHubPage', () => {
  it('renders the page heading', () => {
    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByRole('heading', { name: 'Threads' })).toBeInTheDocument();
  });

  it('renders Weave New button(s)', () => {
    render(<ThreadHubPage />, { wrapper: createWrapper() });
    // Header button is always present; empty-state also has one when no threads
    const weaveButtons = screen.getAllByRole('button', { name: 'Weave New' });
    expect(weaveButtons.length).toBeGreaterThanOrEqual(1);
  });

  it('renders Browse Teachers link', () => {
    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByRole('link', { name: 'Browse Teachers' })).toBeInTheDocument();
  });

  it('shows empty state when no threads', () => {
    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByText('No threads yet.')).toBeInTheDocument();
  });

  it('renders resonance balance cards when summary has balances', () => {
    vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
      makeQueryResult(
        makeThreadHubSummary({
          balances: [{ resonance_id: 1, balance: 55, lifetime_earned: 120, flavor_text: '' }],
        })
      ) as ReturnType<typeof magicQueries.useThreadHubSummary>
    );
    vi.mocked(magicQueries.useCharacterResonances).mockReturnValue(
      makeQueryResult([makeCharacterResonance()]) as ReturnType<
        typeof magicQueries.useCharacterResonances
      >
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByText('Bene')).toBeInTheDocument();
    expect(screen.getByTestId('resonance-balance-amount')).toHaveTextContent('55');
  });

  it('renders threads grouped by target_kind', () => {
    vi.mocked(magicQueries.useThreads).mockReturnValue(
      makeQueryResult({
        count: 2,
        next: null,
        previous: null,
        results: [
          cappedThread({ id: 1, target_kind: 'TRAIT', name: 'Trait Thread' }),
          cappedThread({ id: 2, target_kind: 'TECHNIQUE', name: 'Tech Thread' }),
        ],
      }) as ReturnType<typeof magicQueries.useThreads>
    );
    vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
      makeQueryResult(makeThreadHubSummary()) as ReturnType<typeof magicQueries.useThreadHubSummary>
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByText('Trait Thread')).toBeInTheDocument();
    expect(screen.getByText('Tech Thread')).toBeInTheDocument();
    // "Trait" appears as both the section heading and the badge in ThreadCard — use getAllByText
    expect(screen.getAllByText('Trait').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Technique').length).toBeGreaterThanOrEqual(1);
  });

  it('does not claim there are no threads while no character is known', () => {
    vi.mocked(useAppSelector).mockReturnValue(null);
    vi.mocked(magicQueries.useThreads).mockReturnValue(
      makeQueryResult(undefined) as ReturnType<typeof magicQueries.useThreads>
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.queryByText('No threads yet.')).not.toBeInTheDocument();
  });

  // Regression for #6072.
  it("lists only the browsing character's threads", () => {
    const all = [
      cappedThread({ id: 1, owner: 768, name: 'Own Thread' }),
      cappedThread({ id: 2, owner: 770, name: 'Other Thread' }),
    ];
    vi.mocked(magicQueries.useThreads).mockImplementation(
      (options) =>
        makeQueryResult({
          count: 2,
          next: null,
          previous: null,
          results: all.filter((t) => t.owner === (options?.characterSheetId ?? t.owner)),
        }) as ReturnType<typeof magicQueries.useThreads>
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByText('Own Thread')).toBeInTheDocument();
    expect(screen.queryByText('Other Thread')).not.toBeInTheDocument();
  });

  it('shows ready badge for a thread in ready_thread_ids', () => {
    vi.mocked(magicQueries.useThreads).mockReturnValue(
      makeQueryResult({
        count: 1,
        next: null,
        previous: null,
        results: [cappedThread({ id: 10 })],
      }) as ReturnType<typeof magicQueries.useThreads>
    );
    vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
      makeQueryResult(makeThreadHubSummary({ ready_thread_ids: [10] })) as ReturnType<
        typeof magicQueries.useThreadHubSummary
      >
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByTestId('thread-state-badge-ready')).toBeInTheDocument();
  });

  it('shows near_xp_lock badge for a thread in near_xp_lock_thread_ids', () => {
    vi.mocked(magicQueries.useThreads).mockReturnValue(
      makeQueryResult({
        count: 1,
        next: null,
        previous: null,
        results: [cappedThread({ id: 11 })],
      }) as ReturnType<typeof magicQueries.useThreads>
    );
    vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
      makeQueryResult(
        makeThreadHubSummary({
          near_xp_lock_thread_ids: [
            { thread_id: 11, boundary_level: 30, xp_cost: 10, dev_points_to_boundary: 5 },
          ],
        })
      ) as ReturnType<typeof magicQueries.useThreadHubSummary>
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByTestId('thread-state-badge-near_xp_lock')).toBeInTheDocument();
  });

  it('shows blocked badge for a thread in blocked_thread_ids', () => {
    vi.mocked(magicQueries.useThreads).mockReturnValue(
      makeQueryResult({
        count: 1,
        next: null,
        previous: null,
        results: [cappedThread({ id: 12 })],
      }) as ReturnType<typeof magicQueries.useThreads>
    );
    vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
      makeQueryResult(makeThreadHubSummary({ blocked_thread_ids: [12] })) as ReturnType<
        typeof magicQueries.useThreadHubSummary
      >
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    expect(screen.getByTestId('thread-state-badge-blocked')).toBeInTheDocument();
  });

  it('navigates to /threads/:id when a thread card is clicked', () => {
    vi.mocked(magicQueries.useThreads).mockReturnValue(
      makeQueryResult({
        count: 1,
        next: null,
        previous: null,
        results: [cappedThread({ id: 99 })],
      }) as ReturnType<typeof magicQueries.useThreads>
    );
    vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
      makeQueryResult(makeThreadHubSummary()) as ReturnType<typeof magicQueries.useThreadHubSummary>
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    fireEvent.click(screen.getByTestId('thread-card-99'));
    expect(mockNavigate).toHaveBeenCalledWith('/threads/99');
  });

  it('Weave New button click handler exists (does not throw)', () => {
    render(<ThreadHubPage />, { wrapper: createWrapper() });
    // Empty state renders two "Weave New" elements; click the header button (index 0)
    const weaveButtons = screen.getAllByRole('button', { name: 'Weave New' });
    expect(() => {
      fireEvent.click(weaveButtons[0]);
    }).not.toThrow();
  });

  it('shows loading skeleton for balances when summary is loading', () => {
    vi.mocked(magicQueries.useThreadHubSummary).mockReturnValue(
      makeQueryResult(undefined, true) as ReturnType<typeof magicQueries.useThreadHubSummary>
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    // Skeleton elements use the skeleton role or can be found by their class
    const skeletons = document.querySelectorAll('.animate-pulse, [class*="skeleton"]');
    expect(skeletons.length).toBeGreaterThan(0);
  });

  it('shows loading skeleton for threads when threads are loading', () => {
    vi.mocked(magicQueries.useThreads).mockReturnValue(
      makeQueryResult(undefined, true) as ReturnType<typeof magicQueries.useThreads>
    );

    render(<ThreadHubPage />, { wrapper: createWrapper() });
    const skeletons = document.querySelectorAll('.animate-pulse, [class*="skeleton"]');
    expect(skeletons.length).toBeGreaterThan(0);
  });
});
