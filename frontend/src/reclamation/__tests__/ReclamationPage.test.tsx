/**
 * Regression for #5775: an item taken back is in the claimant's inventory without a reload,
 * and a refusal is shown on the claim.
 */

import { useQuery } from '@tanstack/react-query';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { ReclamationPage } from '../pages/ReclamationPage';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));

const CLAIM = {
  id: 7,
  item_name: 'Silver Cup',
  status: 'open',
  origin: 'victim_report',
  trace_position: 1,
  trace_complete: true,
  steps: [{ position: 0, revealed_text: 'It passed to Rook.' }],
};
const REFUSAL = 'That item is out of your reach for now. Your claim stays open.';

const readInventory = vi.fn();
function Inventory() {
  useQuery({ queryKey: ['inventory', 3], queryFn: readInventory, staleTime: Infinity });
  return null;
}

/** Answer each request of the page; `takeBack` answers the take-back. */
function serve(takeBack: Response) {
  vi.mocked(apiFetch).mockImplementation(async (url) => {
    if (String(url).endsWith('/take-back/')) return takeBack;
    return Response.json({ claims: [CLAIM], claimable: [] });
  });
}

async function stealItBack() {
  renderWithProviders(
    <>
      <Inventory />
      <ReclamationPage />
    </>
  );
  const button = await screen.findByRole('button', { name: 'Steal it back' });
  await waitFor(() => expect(readInventory).toHaveBeenCalledTimes(1));
  await userEvent.click(button);
}

beforeEach(() => {
  readInventory.mockReset().mockResolvedValue([]);
});

it('reads the inventory again when the item is taken back', async () => {
  serve(Response.json({ ...CLAIM, status: 'recovered_taken' }));
  await stealItBack();
  await waitFor(() => expect(readInventory).toHaveBeenCalledTimes(2));
});

it('shows why the item could not be taken back', async () => {
  serve(Response.json({ detail: REFUSAL }, { status: 400 }));
  await stealItBack();
  expect(await screen.findByText(REFUSAL)).toBeVisible();
  expect(readInventory).toHaveBeenCalledTimes(1);
});
