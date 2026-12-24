/**
 * Tests for PullDetailModal.
 *
 * Mocks:
 * - @/magic/api (previewPull) to prevent actual API calls from PullEffectPreview
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';

// ---------------------------------------------------------------------------
// Module mocks
// ---------------------------------------------------------------------------

vi.mock('@/magic/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/magic/api')>();
  return {
    ...actual,
    previewPull: vi.fn(),
    getThreads: vi.fn().mockResolvedValue({ count: 0, next: null, previous: null, results: [] }),
    getCharacterResonances: vi.fn().mockResolvedValue([]),
  };
});

import * as magicApi from '@/magic/api';
import { PullDetailModal } from '../PullDetailModal';
import type { Thread } from '@/magic/types';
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

function facetThread(overrides: Partial<Thread> = {}): Thread {
  return makeThread({
    target_kind: 'FACET',
    name: 'Tidal Surge',
    display_name: overrides.name ?? 'Tidal Surge',
    ...overrides,
  });
}

const mockedPreviewPull = magicApi.previewPull as ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  mockedPreviewPull.mockResolvedValue(makePullPreview());
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe('PullDetailModal', () => {
  it('renders the modal when open=true', () => {
    render(<PullDetailModal thread={facetThread()} open={true} onOpenChange={() => {}} />, {
      wrapper: createWrapper(),
    });

    expect(screen.getByTestId('pull-detail-modal')).toBeInTheDocument();
  });

  it('does not render dialog content when open=false', () => {
    render(<PullDetailModal thread={facetThread()} open={false} onOpenChange={() => {}} />, {
      wrapper: createWrapper(),
    });

    expect(screen.queryByTestId('pull-detail-modal')).not.toBeInTheDocument();
  });

  it('shows the thread name in the dialog title', () => {
    render(
      <PullDetailModal
        thread={facetThread({ name: 'Vow of the Drowned' })}
        open={true}
        onOpenChange={() => {}}
      />,
      { wrapper: createWrapper() }
    );

    expect(screen.getByText('Vow of the Drowned')).toBeInTheDocument();
  });

  it("names an unnamed Gift thread by its Gift, the server's display name", () => {
    render(
      <PullDetailModal
        thread={facetThread({ name: '', display_name: 'Kindling', id: 42 })}
        open={true}
        onOpenChange={() => {}}
      />,
      { wrapper: createWrapper() }
    );

    expect(screen.getByText('Kindling')).toBeInTheDocument();
  });

  it('renders the PullEffectPreview panel inside the modal', () => {
    render(<PullDetailModal thread={facetThread()} open={true} onOpenChange={() => {}} />, {
      wrapper: createWrapper(),
    });

    // PullEffectPreview renders a data-testid="pull-effect-preview"
    expect(screen.getByTestId('pull-effect-preview')).toBeInTheDocument();
  });

  it('calls onOpenChange(false) when the close button is activated', async () => {
    const onOpenChange = vi.fn();
    render(<PullDetailModal thread={facetThread()} open={true} onOpenChange={onOpenChange} />, {
      wrapper: createWrapper(),
    });

    // Radix Dialog close button has sr-only text "Close"
    const closeBtn = screen.getByRole('button', { name: /close/i });
    await userEvent.click(closeBtn);

    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
