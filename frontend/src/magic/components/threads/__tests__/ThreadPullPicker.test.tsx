/**
 * Tests for ThreadPullPicker.
 *
 * Mocks:
 * - @/magic/queries (useApplicablePulls, useThreads)
 * - @/magic/api (previewPull)
 * - ./PullDetailModal (prevent Radix Dialog rendering issues in tests)
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';

// ---------------------------------------------------------------------------
// Module mocks — must be hoisted before any imports that use the mocked modules
// ---------------------------------------------------------------------------

vi.mock('@/magic/queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/magic/queries')>();
  return {
    ...actual,
    useApplicablePulls: vi.fn(),
    useThreads: vi.fn(),
  };
});

vi.mock('@/magic/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/magic/api')>();
  return {
    ...actual,
    previewPull: vi.fn(),
  };
});

// Stub out PullDetailModal to avoid Radix Dialog complexity in unit tests.
vi.mock('../PullDetailModal', () => ({
  PullDetailModal: ({ open, thread }: { open: boolean; thread: { name: string } }) =>
    open ? <div data-testid="pull-detail-modal-stub">{thread.name}</div> : null,
}));

import { ApiError } from '@/lib/errors';
import * as magicQueries from '@/magic/queries';
import * as magicApi from '@/magic/api';
import { ThreadPullPicker } from '../ThreadPullPicker';
import type { ThreadPullPickerProps } from '../ThreadPullPicker';
import type { PayerOption, PullPreviewResponse, Thread, ThreadApplicability } from '@/magic/types';
import type { ApplicablePullsRequest } from '@/magic/types';
import { makePayerOption, makePullPreview, makeThread } from '@/test/utils/threadFixtures';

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

function facetThread(overrides: Partial<Thread> = {}): Thread {
  return makeThread({
    target_kind: 'FACET',
    name: 'Tidal Anchor',
    ...overrides,
  });
}

function makeApplicabilityRow(
  threadId: number,
  applicable: boolean,
  inapplicable_reason?: string,
  inapplicable_reason_label?: string
): ThreadApplicability {
  return {
    thread_id: threadId,
    applicable,
    inapplicable_reason: inapplicable_reason ?? null,
    inapplicable_reason_label: inapplicable_reason_label ?? null,
  };
}

function pullPreview(overrides: Partial<PullPreviewResponse> = {}): PullPreviewResponse {
  return makePullPreview({ resonance_cost: 4, anima_cost: 2, ...overrides });
}

const DEFAULT_ACTION_CONTEXT: ApplicablePullsRequest = {
  technique_id: 42,
};

function defaultProps(overrides?: Partial<ThreadPullPickerProps>): ThreadPullPickerProps {
  return {
    characterSheetId: 100,
    actionContext: DEFAULT_ACTION_CONTEXT,
    selectedPulls: {},
    onPullsChange: vi.fn(),
    showInapplicable: false,
    onToggleInapplicable: vi.fn(),
    ...overrides,
  };
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

const mockedUseApplicablePulls = magicQueries.useApplicablePulls as ReturnType<typeof vi.fn>;
const mockedUseThreads = magicQueries.useThreads as ReturnType<typeof vi.fn>;
const mockedPreviewPull = magicApi.previewPull as ReturnType<typeof vi.fn>;

function mockApplicable(rows: ThreadApplicability[]) {
  mockedUseApplicablePulls.mockReturnValue({ data: rows, isLoading: false, isError: false });
}

function mockThreads(threads: Thread[]) {
  mockedUseThreads.mockReturnValue({
    data: { results: threads, count: threads.length, next: null, previous: null },
    isLoading: false,
    isError: false,
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  mockedPreviewPull.mockResolvedValue(pullPreview());
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('ThreadPullPicker — applicable list renders', () => {
  it('prints the focused-action line unless its set-up has no action to change (#5381)', () => {
    mockThreads([]);
    mockApplicable([]);
    const line = /Changing your focused action may revert paid pulls/;

    const { unmount } = render(<ThreadPullPicker {...defaultProps()} />, {
      wrapper: createWrapper(),
    });
    expect(screen.getByText(line)).toBeInTheDocument();
    unmount();

    // A scene action on someone is fixed before its pull is picked.
    render(<ThreadPullPicker {...defaultProps()} focusedActionNote={false} />, {
      wrapper: createWrapper(),
    });
    expect(screen.queryByText(line)).not.toBeInTheDocument();
  });

  // Regression for #6072.
  it("looks names up in this character's threads, not the whole account's", () => {
    mockThreads([]);
    mockApplicable([]);
    const props = defaultProps();
    render(<ThreadPullPicker {...props} />, { wrapper: createWrapper() });
    expect(mockedUseThreads).toHaveBeenCalledWith({ characterSheetId: props.characterSheetId });
  });

  it('renders thread names from the applicable list', async () => {
    const thread = facetThread({ id: 1, name: 'Tidal Anchor' });
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockThreads([thread]);

    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Tidal Anchor')).toBeInTheDocument();
    });
  });

  it('names an unnamed Gift thread by its Gift, never "Thread #N"', async () => {
    const thread = facetThread({ id: 1, name: '', display_name: 'Kindling' });
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockThreads([thread]);

    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText('Kindling')).toBeInTheDocument();
    });
    expect(screen.queryByText('Unknown thread')).not.toBeInTheDocument();
  });

  it("finds an unnamed Gift thread by typing its Gift's name in the filter", async () => {
    const gift = facetThread({ id: 1, name: '', display_name: 'Kindling' });
    const other = facetThread({ id: 2, name: 'Tidal Anchor' });
    mockApplicable([makeApplicabilityRow(1, true), makeApplicabilityRow(2, true)]);
    mockThreads([gift, other]);

    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });

    await userEvent.type(await screen.findByTestId('thread-name-filter'), 'kindl');

    expect(screen.getByText('Kindling')).toBeInTheDocument();
    expect(screen.queryByText('Tidal Anchor')).not.toBeInTheDocument();
  });

  it('shows the applicable count in the header', async () => {
    const thread = facetThread({ id: 1, name: 'Vow Thread' });
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockThreads([thread]);

    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByText(/1 applicable/)).toBeInTheDocument();
    });
  });

  it('shows "No applicable threads." when none are applicable', () => {
    mockApplicable([]);
    mockThreads([]);

    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });

    expect(screen.getByTestId('no-applicable-threads')).toBeInTheDocument();
  });

  it('renders the tier strip for each applicable thread', async () => {
    const thread = facetThread({ id: 5, name: 'Test Thread' });
    mockApplicable([makeApplicabilityRow(5, true)]);
    mockThreads([thread]);

    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });

    await waitFor(() => {
      expect(screen.getByTestId('tier-btn-5-0')).toBeInTheDocument();
      expect(screen.getByTestId('tier-btn-5-1')).toBeInTheDocument();
      expect(screen.getByTestId('tier-btn-5-2')).toBeInTheDocument();
      expect(screen.getByTestId('tier-btn-5-3')).toBeInTheDocument();
    });
  });
});

describe('ThreadPullPicker — show-inapplicable toggle', () => {
  it('does not render inapplicable rows when toggle is off', async () => {
    const applicable = facetThread({ id: 1, name: 'Applicable Thread' });
    const inapplicable = facetThread({ id: 2, name: 'Inapplicable Thread' });
    mockApplicable([
      makeApplicabilityRow(1, true),
      makeApplicabilityRow(2, false, 'wrong_affinity'),
    ]);
    mockThreads([applicable, inapplicable]);

    render(<ThreadPullPicker {...defaultProps({ showInapplicable: false })} />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(screen.getByText('Applicable Thread')).toBeInTheDocument();
    });
    expect(screen.queryByText('Inapplicable Thread')).not.toBeInTheDocument();
  });

  it('reveals inapplicable rows with reason chips when toggle is on', async () => {
    const applicable = facetThread({ id: 1, name: 'Applicable Thread' });
    const inapplicable = facetThread({ id: 2, name: 'Inapplicable Thread' });
    mockApplicable([
      makeApplicabilityRow(1, true),
      makeApplicabilityRow(
        2,
        false,
        'anchored_on_other_technique',
        'This thread is tied to a technique you are not using.'
      ),
    ]);
    mockThreads([applicable, inapplicable]);

    render(<ThreadPullPicker {...defaultProps({ showInapplicable: true })} />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(screen.getByTestId('inapplicable-row-2')).toBeInTheDocument();
      expect(screen.getByTestId('inapplicable-reason-chip-2')).toBeInTheDocument();
    });
    // The chip reads the server's label, the sentence a refused cast names.
    expect(screen.getByTestId('inapplicable-reason-chip-2')).toHaveTextContent(
      'This thread is tied to a technique you are not using.'
    );
  });

  it('calls onToggleInapplicable when the checkbox is clicked', async () => {
    mockApplicable([]);
    mockThreads([]);
    const onToggleInapplicable = vi.fn();

    render(<ThreadPullPicker {...defaultProps({ onToggleInapplicable })} />, {
      wrapper: createWrapper(),
    });

    await userEvent.click(screen.getByTestId('show-inapplicable-toggle'));
    expect(onToggleInapplicable).toHaveBeenCalledWith(true);
  });
});

describe('ThreadPullPicker — tier selection', () => {
  it('calls onPullsChange with the new tier when a tier button is clicked', async () => {
    const thread = facetThread({ id: 3, name: 'Surging Tide' });
    mockApplicable([makeApplicabilityRow(3, true)]);
    mockThreads([thread]);
    const onPullsChange = vi.fn();

    render(<ThreadPullPicker {...defaultProps({ onPullsChange, selectedPulls: {} })} />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => screen.getByTestId('tier-btn-3-2'));
    await userEvent.click(screen.getByTestId('tier-btn-3-2'));

    expect(onPullsChange).toHaveBeenCalledWith({ 3: 2 });
  });

  it('shows tier 0 selected by default (no entry in selectedPulls)', async () => {
    const thread = facetThread({ id: 4, name: 'Deep Current' });
    mockApplicable([makeApplicabilityRow(4, true)]);
    mockThreads([thread]);

    render(<ThreadPullPicker {...defaultProps({ selectedPulls: {} })} />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => screen.getByTestId('tier-btn-4-0'));
    // Tier 0 should have the active/green styling
    const tier0Btn = screen.getByTestId('tier-btn-4-0');
    expect(tier0Btn).toHaveClass('bg-emerald-500/20');
  });
});

// Regression for #5123. A tier the server refuses answers 400 with its reason; the row
// kept "Loading preview…" for good, so the reason never reached the player.
describe('ThreadPullPicker — a refused tier', () => {
  it("shows the server's sentence in place of the loading text, with the tier still open", async () => {
    mockApplicable([makeApplicabilityRow(7, true)]);
    mockThreads([facetThread({ id: 7 })]);
    // What `previewPull` throws for a 400 `{detail}` (`readErrorDetail`).
    const detail = 'That pull tier is not available yet.';
    mockedPreviewPull.mockRejectedValue(new ApiError(detail, { status: 400, detail }));

    render(<ThreadPullPicker {...defaultProps({ selectedPulls: { 7: 1 } })} />, {
      wrapper: createWrapper(),
    });

    expect(await screen.findByRole('alert')).toHaveTextContent(detail);
    expect(screen.queryByText('Loading preview…')).not.toBeInTheDocument();
    for (const tier of [1, 2, 3]) {
      expect(screen.getByTestId(`tier-btn-7-${tier}`)).toBeEnabled();
    }
  });

  it('drops an earlier refusal while the preview for new inputs is pending', async () => {
    mockApplicable([makeApplicabilityRow(7, true)]);
    mockThreads([facetThread({ id: 7 })]);
    const detail = 'That pull tier is not available yet.';
    mockedPreviewPull.mockRejectedValue(new ApiError(detail, { status: 400, detail }));
    const { rerender } = render(
      <ThreadPullPicker {...defaultProps({ selectedPulls: { 7: 1 } })} />,
      { wrapper: createWrapper() }
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(detail);

    mockedPreviewPull.mockReturnValue(new Promise(() => {}));
    rerender(
      <ThreadPullPicker {...defaultProps({ characterSheetId: 101, selectedPulls: { 7: 1 } })} />
    );

    expect(screen.getByText('Loading preview…')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows a refusal for new inputs in place of the earlier preview', async () => {
    mockApplicable([makeApplicabilityRow(7, true)]);
    mockThreads([facetThread({ id: 7 })]);
    const { rerender } = render(
      <ThreadPullPicker {...defaultProps({ selectedPulls: { 7: 1 } })} />,
      { wrapper: createWrapper() }
    );
    expect(await screen.findByText('−4 resonance')).toBeInTheDocument();
    expect(screen.getByText('−2 anima')).toBeInTheDocument();

    const detail = 'That pull tier is not available yet.';
    mockedPreviewPull.mockRejectedValue(new ApiError(detail, { status: 400, detail }));
    rerender(
      <ThreadPullPicker {...defaultProps({ characterSheetId: 101, selectedPulls: { 7: 1 } })} />
    );

    expect(await screen.findByRole('alert')).toHaveTextContent(detail);
    expect(screen.queryByText('−4 resonance')).not.toBeInTheDocument();
  });
});

describe('ThreadPullPicker — all-tier previews on mount (Fix 1)', () => {
  it('fires previewPull for all 3 paid tiers on row mount', async () => {
    const thread = facetThread({ id: 7, name: 'Costly Pull', resonance: 5 });
    mockApplicable([makeApplicabilityRow(7, true)]);
    mockThreads([thread]);
    mockedPreviewPull.mockResolvedValue(pullPreview());

    render(<ThreadPullPicker {...defaultProps({ selectedPulls: {} })} />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => screen.getByTestId('tier-btn-7-0'));

    // All 3 paid tiers should have fired previewPull on mount.
    await waitFor(() => {
      expect(mockedPreviewPull).toHaveBeenCalledTimes(3);
    });
    expect(mockedPreviewPull).toHaveBeenCalledWith(
      expect.objectContaining({ tier: 1, thread_ids: [7] })
    );
    expect(mockedPreviewPull).toHaveBeenCalledWith(
      expect.objectContaining({ tier: 2, thread_ids: [7] })
    );
    expect(mockedPreviewPull).toHaveBeenCalledWith(
      expect.objectContaining({ tier: 3, thread_ids: [7] })
    );
  });

  it('disables an unaffordable tier before the user clicks it', async () => {
    const thread = facetThread({
      id: 8,
      name: 'Costly Pull',
      resonance: 5,
      resonance_name: 'Sworn',
    });
    mockApplicable([makeApplicabilityRow(8, true)]);
    mockThreads([thread]);

    // Tier 1 unaffordable, tiers 2 and 3 affordable.
    mockedPreviewPull.mockImplementation(({ tier }: { tier: number }) => {
      if (tier === 1) {
        return Promise.resolve(pullPreview({ affordable: false, resonance_cost: 5 }));
      }
      return Promise.resolve(pullPreview({ affordable: true }));
    });

    render(
      <ThreadPullPicker
        {...defaultProps({
          selectedPulls: {},
          balanceByResonanceId: { 5: 4 },
        })}
      />,
      { wrapper: createWrapper() }
    );

    await waitFor(() => screen.getByTestId('tier-btn-8-1'));

    // Wait for tier 1 preview to resolve and disable the button.
    await waitFor(() => {
      const tierBtn = screen.getByTestId('tier-btn-8-1');
      expect(tierBtn).toBeDisabled();
      expect(tierBtn).toHaveClass('opacity-60');
    });

    // Tooltip shows "Needs X resonanceName. You have Y."
    const tierBtn = screen.getByTestId('tier-btn-8-1');
    expect(tierBtn).toHaveAttribute('title', 'Needs 5 Sworn. You have 4.');
  });

  it('leaves unresolved tiers tentatively enabled (null preview = not disabled)', async () => {
    const thread = facetThread({ id: 9, name: 'Slow Thread' });
    mockApplicable([makeApplicabilityRow(9, true)]);
    mockThreads([thread]);

    // previewPull never resolves — simulate pending state.
    mockedPreviewPull.mockReturnValue(new Promise(() => {}));

    render(<ThreadPullPicker {...defaultProps({ selectedPulls: {} })} />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => screen.getByTestId('tier-btn-9-1'));

    // Tiers should be enabled while previews are pending.
    expect(screen.getByTestId('tier-btn-9-1')).not.toBeDisabled();
    expect(screen.getByTestId('tier-btn-9-2')).not.toBeDisabled();
    expect(screen.getByTestId('tier-btn-9-3')).not.toBeDisabled();
  });
});

describe('ThreadPullPicker — unaffordable tier (legacy — selected tier)', () => {
  it('shows unaffordable styling when preview returns affordable=false for selected tier', async () => {
    const thread = facetThread({ id: 7, name: 'Costly Pull' });
    mockApplicable([makeApplicabilityRow(7, true)]);
    mockThreads([thread]);
    mockedPreviewPull.mockResolvedValue(pullPreview({ affordable: false }));

    render(<ThreadPullPicker {...defaultProps({ selectedPulls: { 7: 1 } })} />, {
      wrapper: createWrapper(),
    });

    await waitFor(() => screen.getByTestId('tier-btn-7-1'));

    // Wait for the preview to fire and resolve (no debounce now — resolves immediately).
    await waitFor(
      () => {
        const tierBtn = screen.getByTestId('tier-btn-7-1');
        // Unaffordable tier has muted styling and is disabled.
        expect(tierBtn).toHaveClass('opacity-60');
        expect(tierBtn).toBeDisabled();
      },
      { timeout: 1000 }
    );
  });
});

describe('ThreadPullPicker — auto-revert', () => {
  it('reverts paid pulls that become inapplicable when actionContext changes', async () => {
    const thread = facetThread({ id: 9, name: 'Reverting Thread' });
    // First render: thread 9 is applicable
    mockApplicable([makeApplicabilityRow(9, true)]);
    mockThreads([thread]);
    const onPullsChange = vi.fn();
    const onAutoRevertNotice = vi.fn();

    const { rerender } = render(
      <ThreadPullPicker
        {...defaultProps({
          selectedPulls: { 9: 2 },
          onPullsChange,
          onAutoRevertNotice,
        })}
      />,
      { wrapper: createWrapper() }
    );

    // Re-render with thread 9 now inapplicable
    mockApplicable([makeApplicabilityRow(9, false, 'wrong_affinity')]);

    rerender(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <ThreadPullPicker
          characterSheetId={100}
          actionContext={{ technique_id: 99 }}
          selectedPulls={{ 9: 2 }}
          onPullsChange={onPullsChange}
          showInapplicable={false}
          onToggleInapplicable={vi.fn()}
          onAutoRevertNotice={onAutoRevertNotice}
        />
      </QueryClientProvider>
    );

    await waitFor(() => {
      expect(onPullsChange).toHaveBeenCalledWith({});
    });

    expect(onAutoRevertNotice).toHaveBeenCalledWith(expect.stringContaining('reverted to tier 0'));
  });

  it('does not revert tier-0 pulls even when thread becomes inapplicable', async () => {
    const thread = facetThread({ id: 10, name: 'Always Passive' });
    mockApplicable([makeApplicabilityRow(10, true)]);
    mockThreads([thread]);
    const onPullsChange = vi.fn();

    const { rerender } = render(
      <ThreadPullPicker
        {...defaultProps({
          selectedPulls: { 10: 0 },
          onPullsChange,
        })}
      />,
      { wrapper: createWrapper() }
    );

    mockApplicable([makeApplicabilityRow(10, false, 'wrong_affinity')]);

    rerender(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <ThreadPullPicker
          characterSheetId={100}
          actionContext={{ technique_id: 99 }}
          selectedPulls={{ 10: 0 }}
          onPullsChange={onPullsChange}
          showInapplicable={false}
          onToggleInapplicable={vi.fn()}
        />
      </QueryClientProvider>
    );

    // Tier 0 should NOT trigger a revert call
    await new Promise((r) => setTimeout(r, 50));
    expect(onPullsChange).not.toHaveBeenCalled();
  });
});

describe('ThreadPullPicker — details affordance', () => {
  it('opens the detail modal when the details button is clicked', async () => {
    const thread = facetThread({ id: 6, name: 'Deep Tide' });
    mockApplicable([makeApplicabilityRow(6, true)]);
    mockThreads([thread]);
    // selected tier 1 so the cost+details row renders
    mockedPreviewPull.mockResolvedValue(pullPreview({ resonance_cost: 3, anima_cost: 1 }));

    render(<ThreadPullPicker {...defaultProps({ selectedPulls: { 6: 1 } })} />, {
      wrapper: createWrapper(),
    });

    // Wait for preview to load and details button to appear
    await waitFor(
      () => {
        expect(screen.getByTestId('details-btn-6')).toBeInTheDocument();
      },
      { timeout: 1000 }
    );

    await userEvent.click(screen.getByTestId('details-btn-6'));

    expect(screen.getByTestId('pull-detail-modal-stub')).toBeInTheDocument();
    expect(screen.getByTestId('pull-detail-modal-stub')).toHaveTextContent('Deep Tide');
  });
});

// ---------------------------------------------------------------------------
// Payers (#5123)
// ---------------------------------------------------------------------------

describe('ThreadPullPicker — payer per thread (#5123)', () => {
  const effect = (kind: string, value: number): PayerOption['effects'][number] => ({
    kind,
    authored_value: value,
    level_multiplier: 1,
    scaled_value: value,
    vital_target: null,
    source_thread_id: 1,
    source_thread_level: 3,
    source_tier: 1,
    narrative_snippet: '',
    inactive: false,
    inactive_reason: null,
    capability_name: null,
    capability_value: null,
    resistance_damage_type_name: null,
  });

  const mixed = facetThread({
    id: 1,
    resonance: 1,
    resonance_name: 'Fury',
    resonances: [
      { resonance_id: 1, resonance_name: 'Fury', amount: 30, leads: true },
      { resonance_id: 2, resonance_name: 'Domination', amount: 10, leads: false },
    ],
  });

  function mockMixedPreview(threadId = 1) {
    mockedPreviewPull.mockResolvedValue(
      pullPreview({
        per_thread: [
          {
            thread_id: threadId,
            options: [
              makePayerOption({
                resonance_name: 'Fury',
                balance: 22,
                effects: [effect('FLAT_BONUS', 4)],
              }),
              makePayerOption({
                resonance_id: 2,
                resonance_name: 'Domination',
                effects: [effect('INTENSITY_BUMP', 2)],
              }),
              makePayerOption({ resonance_id: 3, resonance_name: 'Wonder', balance: 9 }),
            ],
          },
        ],
      })
    );
  }

  it('lists every payer with its cost, balance and own perks once a paid tier is chosen', async () => {
    mockThreads([mixed]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockMixedPreview();
    render(<ThreadPullPicker {...defaultProps({ selectedPulls: { 1: 1 } })} />, {
      wrapper: createWrapper(),
    });
    expect(await screen.findByTestId('payer-options-1')).toBeInTheDocument();
    expect(screen.getByTestId('payer-1-1')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByTestId('payer-1-1')).toHaveTextContent('3 Fury (22 available)');
    expect(screen.getByTestId('payer-perks-1-1')).toHaveTextContent('Bonus to this cast+4');
    expect(screen.getByTestId('payer-perks-1-2')).toHaveTextContent('Intensity+2');
    expect(screen.getByTestId('payer-no-perks-1')).toBeInTheDocument();
    expect(screen.getByTestId('thread-makeup-1')).toHaveTextContent(
      'Level 10 mostly Fury, some Domination'
    );
  });

  it('starts on the picked payer and reports a change', async () => {
    mockThreads([mixed]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockMixedPreview();
    const onPayerChange = vi.fn();
    render(
      <ThreadPullPicker
        {...defaultProps({ selectedPulls: { 1: 1 }, payers: { 1: 2 }, onPayerChange })}
      />,
      { wrapper: createWrapper() }
    );
    expect(await screen.findByTestId('payer-1-2')).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(screen.getByTestId('payer-1-3'));
    expect(onPayerChange).toHaveBeenCalledWith(1, 3);
  });

  it('shows no choice on a thread with one resonance', async () => {
    const single = facetThread({
      id: 1,
      resonance: 1,
      resonance_name: 'Domination',
      resonances: [{ resonance_id: 1, resonance_name: 'Domination', amount: 20, leads: true }],
    });
    mockThreads([single]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockedPreviewPull.mockResolvedValue(
      pullPreview({
        per_thread: [
          {
            thread_id: 1,
            options: [
              makePayerOption({ resonance_name: 'Domination', effects: [effect('FLAT_BONUS', 3)] }),
            ],
          },
        ],
      })
    );
    render(<ThreadPullPicker {...defaultProps({ selectedPulls: { 1: 1 } })} />, {
      wrapper: createWrapper(),
    });
    expect(await screen.findByTestId('payer-fixed-1')).toHaveTextContent('Pays with Domination');
    expect(screen.queryByRole('radio', { name: /Domination/ })).not.toBeInTheDocument();
    expect(screen.queryByTestId('payer-options-1')).not.toBeInTheDocument();
  });

  it('opens Inspect perks with the source and the level read', async () => {
    mockThreads([mixed]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockMixedPreview();
    render(<ThreadPullPicker {...defaultProps({ selectedPulls: { 1: 1 } })} />, {
      wrapper: createWrapper(),
    });
    await userEvent.click(await screen.findByTestId('payer-inspect-1-2'));
    const panel = await screen.findByTestId('perk-inspect');
    expect(panel).toHaveTextContent('Domination through Tidal Anchor');
    expect(panel).toHaveTextContent('Domination pull perk for Facet threads, tier 1');
    expect(panel).toHaveTextContent('Thread level used');
    expect(panel).toHaveTextContent('3 (thread is 10; Domination is not its leading resonance)');
  });

  it('keeps a tier open while any held resonance can pay', async () => {
    mockThreads([mixed]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockedPreviewPull.mockResolvedValue(
      pullPreview({
        affordable: false,
        per_thread: [
          {
            thread_id: 1,
            options: [
              makePayerOption({ resonance_name: 'Fury', balance: 1 }),
              makePayerOption({ resonance_id: 2, resonance_name: 'Domination' }),
            ],
          },
        ],
      })
    );
    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });
    await waitFor(() => expect(mockedPreviewPull).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(screen.getByTestId('tier-btn-1-1')).not.toBeDisabled());
  });
  it('lets a single-resonance thread whose own resonance cannot pay name another payer', async () => {
    const single = facetThread({
      id: 1,
      resonance: 1,
      resonance_name: 'Domination',
      resonances: [{ resonance_id: 1, resonance_name: 'Domination', amount: 20, leads: true }],
    });
    mockThreads([single]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockedPreviewPull.mockResolvedValue(
      pullPreview({
        affordable: false,
        per_thread: [
          {
            thread_id: 1,
            options: [
              makePayerOption({ resonance_name: 'Domination', balance: 1 }),
              makePayerOption({ resonance_id: 2, resonance_name: 'Fury', balance: 22 }),
            ],
          },
        ],
      })
    );
    const onPayerResolve = vi.fn();
    render(<ThreadPullPicker {...defaultProps({ selectedPulls: { 1: 1 }, onPayerResolve })} />, {
      wrapper: createWrapper(),
    });
    expect(await screen.findByTestId('payer-options-1')).toBeInTheDocument();
    expect(screen.queryByTestId('payer-fixed-1')).not.toBeInTheDocument();
    // The tier stays open, and the first resonance that can pay is where it starts.
    expect(screen.getByTestId('tier-btn-1-1')).not.toBeDisabled();
    await waitFor(() => expect(onPayerResolve).toHaveBeenLastCalledWith(1, 2));
  });

  it('disables a tier on a single-resonance thread whose own resonance cannot pay it', async () => {
    const single = facetThread({
      id: 1,
      resonance: 1,
      resonances: [{ resonance_id: 1, resonance_name: 'Bene', amount: 20, leads: true }],
    });
    mockThreads([single]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockedPreviewPull.mockResolvedValue(
      pullPreview({
        affordable: false,
        per_thread: [{ thread_id: 1, options: [makePayerOption({ balance: 1 })] }],
      })
    );
    render(<ThreadPullPicker {...defaultProps()} />, { wrapper: createWrapper() });
    await waitFor(() => expect(screen.getByTestId('tier-btn-1-1')).toBeDisabled());
  });
  it('keeps naming a payer for a pulled thread whose row a name filter hides', async () => {
    mockThreads([mixed]);
    mockApplicable([makeApplicabilityRow(1, true)]);
    mockMixedPreview();
    const onPayerResolve = vi.fn();
    render(
      <ThreadPullPicker
        {...defaultProps({ selectedPulls: { 1: 1 }, payers: { 1: 2 }, onPayerResolve })}
      />,
      { wrapper: createWrapper() }
    );
    await waitFor(() => expect(onPayerResolve).toHaveBeenLastCalledWith(1, 2));
    onPayerResolve.mockClear();

    await userEvent.type(screen.getByTestId('thread-name-filter'), 'zzz');
    await waitFor(() => expect(screen.queryByTestId('payer-options-1')).not.toBeInTheDocument());
    // The row is hidden, not dropped from the pull: nothing is reported for it.
    expect(onPayerResolve).not.toHaveBeenCalled();
  });
});
