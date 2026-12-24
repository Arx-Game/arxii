/**
 * TradePanel Tests (#2990)
 *
 * Covers:
 *   1. Proposed + viewer is the invited party -> shows Accept.
 *   2. Active -> renders both sides' stakes/coin/confirm state, my side first.
 *   3. Confirm dispatches useConfirmTrade.
 *   4. Staging an inventory item dispatches useStageTradeItem with its game_object id.
 *   5. A rejected mutation surfaces the server's error message inline.
 */

import { render, screen, fireEvent } from '@testing-library/react';
import { vi } from 'vitest';
import { TradePanel } from '../TradePanel';
import type { TradeSession } from '../../api';

vi.mock('../../queries', () => ({
  useAcceptTrade: vi.fn(),
  useStageTradeItem: vi.fn(),
  useUnstageTradeItem: vi.fn(),
  useSetTradeCoin: vi.fn(),
  useConfirmTrade: vi.fn(),
  useCancelTrade: vi.fn(),
}));

vi.mock('@/inventory/hooks/useInventory', () => ({
  useInventory: vi.fn(() => ({ data: [] })),
}));

import {
  useAcceptTrade,
  useCancelTrade,
  useConfirmTrade,
  useSetTradeCoin,
  useStageTradeItem,
  useUnstageTradeItem,
} from '../../queries';
import { useInventory } from '@/inventory/hooks/useInventory';

function idleMutation(overrides: Record<string, unknown> = {}) {
  return { mutateAsync: vi.fn().mockResolvedValue(undefined), isPending: false, ...overrides };
}

function baseSession(overrides: Partial<TradeSession> = {}): TradeSession {
  return {
    id: 1,
    viewer_is_initiator: true,
    initiator_name: 'Alice',
    counterparty_name: 'Bob',
    partner_persona_id: 7,
    status: 'active',
    initiator_confirmed: false,
    counterparty_confirmed: false,
    initiator_coppers: 0,
    counterparty_coppers: 0,
    item_stakes: [],
    created_at: '2026-08-15T00:00:00Z',
    resolved_at: null,
    ...overrides,
  };
}

describe('TradePanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAcceptTrade).mockReturnValue(idleMutation() as never);
    vi.mocked(useStageTradeItem).mockReturnValue(idleMutation() as never);
    vi.mocked(useUnstageTradeItem).mockReturnValue(idleMutation() as never);
    vi.mocked(useSetTradeCoin).mockReturnValue(idleMutation() as never);
    vi.mocked(useConfirmTrade).mockReturnValue(idleMutation() as never);
    vi.mocked(useCancelTrade).mockReturnValue(idleMutation() as never);
    vi.mocked(useInventory).mockReturnValue({ data: [] } as never);
  });

  it('shows Accept for the invited party on a proposed trade', () => {
    const session = baseSession({ status: 'proposed', viewer_is_initiator: false });

    // The invited party.
    render(<TradePanel session={session} actorCharacterId={200} />);
    expect(screen.getByTestId('accept-trade-button')).toBeInTheDocument();
  });

  it.each([
    [false, 'Decline'],
    [true, 'Cancel'],
  ])('ends a proposed trade (viewer proposed it: %s) with %s', (viewer_is_initiator, label) => {
    const cancelTrade = idleMutation();
    vi.mocked(useCancelTrade).mockReturnValue(cancelTrade as never);
    const session = baseSession({ status: 'proposed', viewer_is_initiator });
    render(<TradePanel session={session} actorCharacterId={200} />);
    fireEvent.click(screen.getByRole('button', { name: label }));
    expect(cancelTrade.mutateAsync).toHaveBeenCalled();
  });

  it('keeps the trade on screen when the inventory cannot be read', () => {
    const session = baseSession();
    vi.mocked(useInventory).mockReturnValue({ data: undefined, isError: true } as never);
    render(<TradePanel session={session} actorCharacterId={200} />);
    expect(useInventory).toHaveBeenCalledWith(200, { throwOnError: false });
    expect(screen.getByText('Items could not be loaded.')).toBeInTheDocument();
    expect(screen.getByTestId('confirm-trade-button')).toBeEnabled();
  });

  it('renders both sides for an active trade', () => {
    const session = baseSession({
      initiator_coppers: 30,
      counterparty_coppers: 10,
      counterparty_confirmed: true,
      item_stakes: [
        {
          id: 1,
          item_instance: 5,
          item_name: 'A Sword',
          offered_by_me: true,
          offered_by_name: 'Alice',
          staked_at: '2026-08-15T00:00:00Z',
        },
      ],
    });

    // Viewer is the initiator.
    render(<TradePanel session={session} actorCharacterId={100} />);

    expect(screen.getByTestId('trade-side-Your Offer')).toHaveTextContent('A Sword');
    expect(screen.getByTestId('trade-side-Your Offer')).toHaveTextContent('3s');
    expect(screen.getByTestId('trade-side-Their Offer')).toHaveTextContent('1s');
    expect(screen.getByTestId('trade-confirmed-Their Offer')).toHaveTextContent('Confirmed');
  });

  it('dispatches confirm on click', () => {
    const confirmMutation = idleMutation();
    vi.mocked(useConfirmTrade).mockReturnValue(confirmMutation as never);
    const session = baseSession();

    render(<TradePanel session={session} actorCharacterId={100} />);
    fireEvent.click(screen.getByTestId('confirm-trade-button'));

    expect(confirmMutation.mutateAsync).toHaveBeenCalled();
  });

  it('stages an inventory item by its game_object id', () => {
    const stageMutation = idleMutation();
    vi.mocked(useStageTradeItem).mockReturnValue(stageMutation as never);
    vi.mocked(useInventory).mockReturnValue({
      data: [
        {
          id: 9,
          game_object_id: 555,
          display_name: 'A Ring',
        },
      ],
    } as never);
    const session = baseSession();

    render(<TradePanel session={session} actorCharacterId={100} />);
    fireEvent.click(screen.getByTestId('stage-item-9'));

    expect(stageMutation.mutateAsync).toHaveBeenCalledWith(555);
  });

  it('surfaces a rejected mutation error inline', async () => {
    vi.mocked(useConfirmTrade).mockReturnValue(
      idleMutation({
        mutateAsync: vi.fn().mockRejectedValue(new Error('Adjacency lost.')),
      }) as never
    );
    const session = baseSession();

    render(<TradePanel session={session} actorCharacterId={100} />);
    fireEvent.click(screen.getByTestId('confirm-trade-button'));

    expect(await screen.findByTestId('trade-error')).toHaveTextContent('Adjacency lost.');
  });
});
