/**
 * Regression for #5757: buying an unfinished piece opens the form that names it, and a piece
 * without a name stays listed on the page until it has one.
 */

import { useQuery } from '@tanstack/react-query';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { inventoryKeys } from '@/inventory/hooks/useInventory';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { FinishingPass, MarketSquare } from '../api';
import { MarketPage } from '../MarketPage';

vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => ({ entry: { character_id: 3 }, name: 'Linnet' }),
}));
vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  dispatchMarketAction: vi.fn(),
  getMarketSquares: vi.fn(),
  getServiceOffers: vi.fn(),
  runMarketAction: vi.fn(),
}));
vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { toast } from 'sonner';
import { apiFetch } from '@/evennia_replacements/api';
import { dispatchMarketAction, getMarketSquares, getServiceOffers, runMarketAction } from '../api';

const SQUARE: MarketSquare = {
  id: 1,
  name: 'Lantern Square',
  realm: null,
  stalls: [
    {
      id: 2,
      name: "Corwen's Bench",
      owner_name: 'Corwen',
      stock_listings: [],
      ware_listings: [
        {
          id: 7,
          item_instance: 12,
          item_name: 'Plain Coat',
          seller_name: 'Corwen',
          price: 100,
          open_style_slot: true,
          open_facet_slot: false,
          listed_at: '2026-12-01T00:00:00Z',
        },
      ],
    },
  ],
};
const HAT: FinishingPass = { id: 40, listing: 6, item_instance: 11, item_name: 'Plain Hat' };

/** What `/api/items/finishing-passes/` answers. */
function waiting(...pieces: FinishingPass[]) {
  return { ok: true, json: () => Promise.resolve({ results: pieces }) } as Response;
}

const readWorn = vi.fn();

/** Another part of the page that shows what she wears. */
function Worn() {
  useQuery({ queryKey: inventoryKeys.equipped(3), queryFn: readWorn, staleTime: Infinity });
  return null;
}

const user = userEvent.setup({ pointerEventsCheck: 0 });

describe('MarketPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(getMarketSquares).mockResolvedValue([SQUARE]);
    vi.mocked(getServiceOffers).mockResolvedValue([]);
    vi.mocked(dispatchMarketAction).mockResolvedValue('Done.');
    vi.mocked(runMarketAction).mockResolvedValue({
      message: 'Done.',
      data: { finishing_pass_id: 41 },
    });
  });

  it('opens the form for the piece just bought and sends the words with its right', async () => {
    vi.mocked(apiFetch).mockResolvedValue(waiting(HAT));
    renderWithProviders(<MarketPage />);
    await screen.findByText('Plain Hat');
    await user.click(screen.getByRole('button', { name: 'Buy' }));

    const form = await screen.findByRole('dialog', { name: 'Plain Coat' });
    expect(runMarketAction).toHaveBeenCalledWith(3, 'market_buy_ware', { listing_id: 7 });
    expect(within(form).getByRole('button', { name: 'Finish' })).toBeDisabled();
    await user.type(within(form).getByLabelText('Name'), 'The Grey Rider');
    await user.type(within(form).getByLabelText('Description'), 'Grey wool.');
    vi.mocked(apiFetch).mockResolvedValue(waiting(HAT));
    await user.click(within(form).getByRole('button', { name: 'Finish' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(dispatchMarketAction).toHaveBeenLastCalledWith(3, 'market_finish_ware', {
      finishing_pass_id: 41,
      name: 'The Grey Rider',
      description: 'Grey wool.',
    });
    await waitFor(() => expect(screen.getAllByRole('button', { name: 'Name it' })).toHaveLength(1));
  });

  it('lists a piece that still waits for its name, and nothing when none does', async () => {
    vi.mocked(apiFetch).mockResolvedValue(waiting(HAT));
    const page = renderWithProviders(<MarketPage />);
    await user.click(await screen.findByRole('button', { name: 'Name it' }));
    expect(await screen.findByRole('dialog', { name: 'Plain Hat' })).toBeInTheDocument();
    page.unmount();

    vi.mocked(apiFetch).mockResolvedValue(waiting());
    renderWithProviders(<MarketPage />);
    await screen.findByText('Plain Coat');
    expect(screen.queryByText('Waiting for a name')).not.toBeInTheDocument();
  });

  it('reads what she wears again once a piece has its name', async () => {
    // Regression for a hat she already wore: it kept its old name among the things she wears.
    readWorn.mockResolvedValue([]);
    vi.mocked(apiFetch).mockResolvedValue(waiting(HAT));
    renderWithProviders(
      <>
        <Worn />
        <MarketPage />
      </>
    );
    await user.click(await screen.findByRole('button', { name: 'Name it' }));
    await user.type(await screen.findByLabelText('Name'), 'The Grey Rider');
    expect(readWorn).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole('button', { name: 'Finish' }));
    await waitFor(() => expect(readWorn).toHaveBeenCalledTimes(2));
  });

  it('opens the form also when the pieces waiting for a name do not load', async () => {
    vi.mocked(apiFetch).mockResolvedValue({ ok: false, status: 500 } as Response);
    renderWithProviders(<MarketPage />);
    await user.click(await screen.findByRole('button', { name: 'Buy' }));
    expect(await screen.findByRole('dialog', { name: 'Plain Coat' })).toBeInTheDocument();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('opens no form when the sale is refused', async () => {
    vi.mocked(apiFetch).mockResolvedValue(waiting());
    vi.mocked(runMarketAction).mockRejectedValue(new Error('That piece has already sold.'));
    renderWithProviders(<MarketPage />);
    await user.click(await screen.findByRole('button', { name: 'Buy' }));
    await waitFor(() => expect(runMarketAction).toHaveBeenCalled());
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
