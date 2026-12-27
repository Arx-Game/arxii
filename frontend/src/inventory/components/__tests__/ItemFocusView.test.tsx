/**
 * ItemFocusView component tests.
 *
 * The component fetches via ``useVisibleItemDetail``; we mock that hook
 * to drive each branch (loading / error / data) and assert the rendered
 * markup matches the design contract from Task 8 (markdown description,
 * quality tier border accent, stats, no action buttons).
 */

import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { emitActionResult } from '@/hooks/actionResultBus';
import type { UseQueryResult } from '@tanstack/react-query';

import { ItemFocusView } from '../ItemFocusView';
import type { ItemInstance } from '../../types';

vi.mock('../../hooks/useVisibleItemDetail', () => ({
  useVisibleItemDetail: vi.fn(),
}));

// Whether the action went out, as the socket answers.
const executeActionMock = vi.fn((..._args: unknown[]) => true);
vi.mock('@/hooks/useGameSocket', () => ({
  useGameSocket: () => ({
    connect: vi.fn(),
    disconnectAll: vi.fn(),
    send: vi.fn(),
    executeAction: executeActionMock,
  }),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

import * as visibleItemHooks from '../../hooks/useVisibleItemDetail';
import { toast } from 'sonner';
import { makeItemInstance } from '@/test/utils/itemFixtures';

type ItemDetailQueryResult = UseQueryResult<ItemInstance, Error>;

function mockUseVisibleItemDetail(partial: Partial<ItemDetailQueryResult>) {
  vi.mocked(visibleItemHooks.useVisibleItemDetail).mockReturnValue({
    data: undefined,
    error: null,
    isLoading: false,
    isError: false,
    isSuccess: false,
    isPending: false,
    isFetching: false,
    isStale: false,
    isPlaceholderData: false,
    refetch: vi.fn(),
    status: 'success',
    fetchStatus: 'idle',
    ...partial,
  } as unknown as ItemDetailQueryResult);
}

function silverBrooch(overrides: Partial<ItemInstance> = {}): ItemInstance {
  return makeItemInstance({
    id: 7,
    game_object_id: 700,
    template: {
      ...makeItemInstance().template,
      id: 70,
      name: 'Silver Brooch',
      weight: '0.10',
      value: 50,
    },
    quality_tier: {
      id: 4,
      name: 'Exquisite',
      color_hex: '#a855f7',
      numeric_min: 75,
      numeric_max: 90,
      stat_multiplier: '1.25',
      sort_order: 4,
    },
    display_name: 'Silver Brooch',
    display_description:
      'A delicate **silver brooch** etched with:\n\n- looping vines\n- a single garnet\n\nIts clasp turns smoothly.',
    ...overrides,
  });
}

const itemRef = { id: 7, name: 'Silver Brooch' };

describe('ItemFocusView', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders without crashing in the loading state', () => {
    mockUseVisibleItemDetail({ isLoading: true, isPending: true, status: 'pending' });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    expect(screen.getByTestId('item-focus-loading')).toBeInTheDocument();
  });

  it('renders the unavailable fallback on error', () => {
    mockUseVisibleItemDetail({ isError: true, error: new Error('not found'), status: 'error' });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    expect(screen.getByText('Silver Brooch')).toBeInTheDocument();
    expect(screen.getByText(/item details unavailable/i)).toBeInTheDocument();
  });

  it('renders the item name and quality tier badge when data resolves', () => {
    mockUseVisibleItemDetail({ data: silverBrooch(), isSuccess: true });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    expect(screen.getByRole('heading', { name: 'Silver Brooch' })).toBeInTheDocument();
    expect(screen.getByText('Exquisite')).toBeInTheDocument();
  });

  it('renders the markdown description with bold and list items', () => {
    mockUseVisibleItemDetail({ data: silverBrooch(), isSuccess: true });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    // **silver brooch** -> <strong>silver brooch</strong>
    expect(screen.getByText('silver brooch')).toBeInTheDocument();
    // List items render as plain text
    expect(screen.getByText('looping vines')).toBeInTheDocument();
    expect(screen.getByText('a single garnet')).toBeInTheDocument();
    // Container has the prose+description testid
    expect(screen.getByTestId('item-focus-description')).toBeInTheDocument();
  });

  it('renders the stats grid with weight, size, and value', () => {
    mockUseVisibleItemDetail({ data: silverBrooch(), isSuccess: true });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    expect(screen.getByText(/weight/i)).toBeInTheDocument();
    expect(screen.getByText(/size/i)).toBeInTheDocument();
    expect(screen.getByText(/value/i)).toBeInTheDocument();
    expect(screen.getByText('0.10')).toBeInTheDocument();
    expect(screen.getByText('50')).toBeInTheDocument();
  });

  it('applies the quality tier color as the image left-border accent', () => {
    mockUseVisibleItemDetail({ data: silverBrooch(), isSuccess: true });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    const imageWrapper = screen.getByTestId('item-focus-image') as HTMLElement;
    expect(imageWrapper.style.borderLeftColor).toBeTruthy();
    // jsdom normalizes hex to rgb — #a855f7 -> rgb(168, 85, 247)
    expect(imageWrapper.style.borderLeftColor.toLowerCase()).toContain('168, 85, 247');
  });

  it('falls back to the first letter when no display image is provided', () => {
    mockUseVisibleItemDetail({ data: silverBrooch({ display_image_url: null }), isSuccess: true });
    const { container } = renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    const initialEl = container.querySelector('[data-fallback-initial]');
    expect(initialEl?.textContent).toBe('S');
  });

  it('passes undefined to useVisibleItemDetail when observerId is null', () => {
    // Disables the underlying fetch — without an observer the backend
    // would 404 for non-staff. Render still completes.
    mockUseVisibleItemDetail({ data: undefined, isLoading: false, isError: false });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={null} />);
    expect(visibleItemHooks.useVisibleItemDetail).toHaveBeenCalledWith(itemRef.id, undefined);
  });

  it('does NOT render any action buttons (read-only sidebar drill-in)', () => {
    mockUseVisibleItemDetail({ data: silverBrooch(), isSuccess: true });
    renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);
    // None of the wardrobe-style actions should appear here.
    expect(screen.queryByRole('button', { name: /^wear$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^remove$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^drop$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^give$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^put in$/i })).not.toBeInTheDocument();
  });

  // -------------------------------------------------------------------
  // #1909: steal affordance (visibility = eligibility)
  // -------------------------------------------------------------------

  describe('steal affordance (#1909)', () => {
    it('renders NO Steal button when can_steal is false — not even a disabled one', () => {
      mockUseVisibleItemDetail({ data: silverBrooch({ can_steal: false }), isSuccess: true });
      renderWithProviders(<ItemFocusView item={itemRef} observerId={1} character="Aria" />);
      expect(screen.queryByRole('button', { name: /steal/i })).not.toBeInTheDocument();
    });

    it('renders Steal when can_steal is true and dispatches steal with game_object_id', async () => {
      const user = userEvent.setup();
      mockUseVisibleItemDetail({ data: silverBrooch({ can_steal: true }), isSuccess: true });
      renderWithProviders(<ItemFocusView item={itemRef} observerId={1} character="Aria" />);

      const stealButton = screen.getByRole('button', { name: /steal/i });
      expect(stealButton).toBeEnabled();
      await user.click(stealButton);

      // game_object_id (700), NOT the ItemInstance id (7).
      expect(executeActionMock).toHaveBeenCalledWith('Aria', 'steal', { target_id: 700 });
      // stealPending set on dispatch — button disabled while awaiting result.
      expect(stealButton).toBeDisabled();
    });

    it('waits for no answer when the steal was not sent', async () => {
      // Regression for #5995. The button stayed disabled, and the next answer of any kind
      // closed the item as stolen.
      const user = userEvent.setup();
      const onStolen = vi.fn();
      executeActionMock.mockReturnValueOnce(false);
      mockUseVisibleItemDetail({ data: silverBrooch({ can_steal: true }), isSuccess: true });
      renderWithProviders(
        <ItemFocusView item={itemRef} observerId={1} character="Aria" onStolen={onStolen} />
      );

      await user.click(screen.getByRole('button', { name: /steal/i }));

      expect(screen.getByRole('button', { name: /steal/i })).toBeEnabled();
      act(() => emitActionResult({ success: true, message: 'You sit down.', data: null }));
      expect(onStolen).not.toHaveBeenCalled();
    });

    it('ignores an action result that arrives when no steal is pending', async () => {
      const onStolen = vi.fn();
      mockUseVisibleItemDetail({ data: silverBrooch({ can_steal: true }), isSuccess: true });
      renderWithProviders(
        <ItemFocusView item={itemRef} observerId={1} character="Aria" onStolen={onStolen} />
      );

      // An unrelated action (someone's equip, say) succeeds on the shared
      // keyless bus without any steal having been dispatched here.
      emitActionResult({ success: true, message: 'You put on the coat.', data: null });

      await waitFor(() => {
        expect(onStolen).not.toHaveBeenCalled();
      });
      expect(screen.getByRole('button', { name: /steal/i })).toBeEnabled();
    });

    it('calls onStolen and clears pending on the result matching a dispatched steal', async () => {
      const user = userEvent.setup();
      const onStolen = vi.fn();
      mockUseVisibleItemDetail({ data: silverBrooch({ can_steal: true }), isSuccess: true });
      renderWithProviders(
        <ItemFocusView item={itemRef} observerId={1} character="Aria" onStolen={onStolen} />
      );

      await user.click(screen.getByRole('button', { name: /steal/i }));
      act(() => {
        emitActionResult({ success: true, message: 'You take the brooch.', data: null });
      });

      await waitFor(() => {
        expect(onStolen).toHaveBeenCalledTimes(1);
      });
      expect(screen.getByRole('button', { name: /steal/i })).toBeEnabled();
    });

    it('surfaces an error toast and re-enables the button on a failed steal result', async () => {
      const user = userEvent.setup();
      const onStolen = vi.fn();
      mockUseVisibleItemDetail({ data: silverBrooch({ can_steal: true }), isSuccess: true });
      renderWithProviders(
        <ItemFocusView item={itemRef} observerId={1} character="Aria" onStolen={onStolen} />
      );

      await user.click(screen.getByRole('button', { name: /steal/i }));
      act(() => {
        emitActionResult({ success: false, message: 'They catch your hand.', data: null });
      });

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith('They catch your hand.');
      });
      expect(onStolen).not.toHaveBeenCalled();
      expect(screen.getByRole('button', { name: /steal/i })).toBeEnabled();
    });

    it('does not dispatch when no character is active', async () => {
      const user = userEvent.setup();
      mockUseVisibleItemDetail({ data: silverBrooch({ can_steal: true }), isSuccess: true });
      renderWithProviders(<ItemFocusView item={itemRef} observerId={1} />);

      await user.click(screen.getByRole('button', { name: /steal/i }));

      expect(executeActionMock).not.toHaveBeenCalled();
    });
  });
});
