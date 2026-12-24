import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { PullPreviewResponse, Thread } from '../../../types';

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

vi.mock('@/magic/api', () => ({
  previewPull: vi.fn(),
  getThreads: vi.fn().mockResolvedValue({ count: 0, next: null, previous: null, results: [] }),
  getCharacterResonances: vi.fn().mockResolvedValue([]),
}));

import * as magicApi from '@/magic/api';
import { PullEffectPreview } from '../PullEffectPreview';
import { makePullPreview, makeThread } from '@/test/utils/threadFixtures';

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

const relationshipThread = (overrides: Partial<Thread> = {}): Thread =>
  makeThread({
    target_kind: 'RELATIONSHIP_TRACK',
    display_name: overrides.name ?? 'Test Thread',
    ...overrides,
  });

const pullPreview = (overrides: Partial<PullPreviewResponse> = {}): PullPreviewResponse =>
  makePullPreview({ resonance_cost: 5, anima_cost: 2, ...overrides });

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.mocked(magicApi.previewPull).mockResolvedValue(pullPreview());
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('PullEffectPreview', () => {
  it('renders the component', () => {
    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });
    expect(screen.getByTestId('pull-effect-preview')).toBeInTheDocument();
    expect(screen.getByTestId('tier-radio-1')).toBeInTheDocument();
    expect(screen.getByTestId('tier-radio-2')).toBeInTheDocument();
    expect(screen.getByTestId('tier-radio-3')).toBeInTheDocument();
  });

  it('calls previewPull after debounce on mount (tier=1)', async () => {
    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });

    // Wait for debounce to fire and previewPull to be called
    await waitFor(
      () => {
        expect(magicApi.previewPull).toHaveBeenCalledOnce();
        expect(magicApi.previewPull).toHaveBeenCalledWith({
          character_sheet_id: 100,
          tier: 1,
          thread_ids: [1],
        });
      },
      { timeout: 1000 }
    );
  });

  it('refetches when tier changes', async () => {
    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });

    // Initial fetch
    await waitFor(() => expect(magicApi.previewPull).toHaveBeenCalledTimes(1), {
      timeout: 1000,
    });

    // Change to tier 2
    fireEvent.click(screen.getByTestId('tier-radio-2'));

    await waitFor(
      () => {
        expect(magicApi.previewPull).toHaveBeenCalledTimes(2);
        expect(magicApi.previewPull).toHaveBeenLastCalledWith(expect.objectContaining({ tier: 2 }));
      },
      { timeout: 1000 }
    );
  });

  it('shows unaffordable indicator when preview.affordable is false', async () => {
    vi.mocked(magicApi.previewPull).mockResolvedValue(pullPreview({ affordable: false }));

    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });

    await waitFor(
      () => {
        expect(screen.getByTestId('preview-unaffordable')).toBeInTheDocument();
      },
      { timeout: 1000 }
    );
  });

  it('shows capped_intensity warning when capped', async () => {
    vi.mocked(magicApi.previewPull).mockResolvedValue(pullPreview({ capped_intensity: true }));

    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });

    await waitFor(
      () => {
        expect(screen.getByTestId('preview-capped-intensity')).toBeInTheDocument();
      },
      { timeout: 1000 }
    );
  });

  it('shows pull-preview-note directing player to combat cast/clash', () => {
    // The standalone "Pull Now" button was removed — pulls are now declared
    // inline via the combat cast/clash dispatch. The preview panel shows a note
    // directing the player to the combat UI instead.
    render(
      <PullEffectPreview thread={relationshipThread({ target_kind: 'RELATIONSHIP_TRACK' })} />,
      {
        wrapper: createWrapper(),
      }
    );
    expect(screen.getByTestId('pull-preview-note')).toBeInTheDocument();
    expect(screen.queryByTestId('pull-now-button')).not.toBeInTheDocument();
    expect(screen.queryByTestId('pull-combat-context-note')).not.toBeInTheDocument();
  });

  it('renders effects list from preview', async () => {
    vi.mocked(magicApi.previewPull).mockResolvedValue(
      pullPreview({
        resolved_effects: [
          {
            kind: 'FLAT_BONUS',
            authored_value: 5,
            level_multiplier: 1,
            scaled_value: 5,
            vital_target: null,
            source_thread_id: 1,
            source_thread_level: 10,
            source_tier: 1,
            narrative_snippet: 'A flat bonus.',
            inactive: false,
            inactive_reason: null,
            capability_name: null,
            capability_value: null,
            resistance_damage_type_name: null,
          },
        ],
      })
    );

    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });

    await waitFor(
      () => {
        expect(screen.getByTestId('preview-effects-list')).toBeInTheDocument();
        expect(screen.getByTestId('effect-row-FLAT_BONUS')).toBeInTheDocument();
      },
      { timeout: 1000 }
    );
    // The wording every perk row uses: what it does, with a signed value.
    expect(screen.getByTestId('effect-row-FLAT_BONUS')).toHaveTextContent('Bonus to this cast+5');
  });

  it('names the capability a perk grants and shows its magnitude', async () => {
    vi.mocked(magicApi.previewPull).mockResolvedValue(
      pullPreview({
        resolved_effects: [
          {
            kind: 'CAPABILITY_GRANT',
            authored_value: null,
            level_multiplier: 1,
            scaled_value: null as unknown as number,
            vital_target: null,
            source_thread_id: 1,
            source_thread_level: 10,
            source_tier: 1,
            narrative_snippet: '',
            inactive: false,
            inactive_reason: null,
            capability_name: 'Cowed',
            capability_value: 2,
            resistance_damage_type_name: null,
          },
        ],
      })
    );

    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });

    const row = await screen.findByTestId('effect-row-CAPABILITY_GRANT', {}, { timeout: 1000 });
    expect(row).toHaveTextContent('Grants Cowed2');
    expect(row).not.toHaveTextContent('null');
  });

  it('shows inactive_reason for inactive effects', async () => {
    vi.mocked(magicApi.previewPull).mockResolvedValue(
      pullPreview({
        resolved_effects: [
          {
            kind: 'CAPABILITY_GRANT',
            authored_value: null,
            level_multiplier: 1,
            scaled_value: 0,
            vital_target: null,
            source_thread_id: 1,
            source_thread_level: 10,
            source_tier: 1,
            narrative_snippet: '',
            inactive: true,
            inactive_reason: 'Requires higher tier',
            capability_name: null,
            capability_value: null,
            resistance_damage_type_name: null,
          },
        ],
      })
    );

    render(<PullEffectPreview thread={relationshipThread()} />, { wrapper: createWrapper() });

    await waitFor(
      () => {
        expect(screen.getByTestId('effect-inactive-reason')).toBeInTheDocument();
        expect(screen.getByText('Requires higher tier')).toBeInTheDocument();
      },
      { timeout: 1000 }
    );
  });
});
