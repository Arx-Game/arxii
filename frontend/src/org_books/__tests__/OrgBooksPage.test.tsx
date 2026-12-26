/** Regression for #5775: collected stones are in the collector's inventory without a reload. */

import { useQuery } from '@tanstack/react-query';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { OrgBooksPage } from '../pages/OrgBooksPage';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));
vi.mock('@/npc_services/components/NPCInteractionDialog', () => ({
  NPCInteractionDialog: ({ onConcluded }: { onConcluded?: () => void }) => (
    <button onClick={onConcluded}>Dispatch a collection</button>
  ),
}));

const BOOKS = {
  organization_id: 4,
  organization_name: 'House Coffers',
  balance: 0,
  graft_pct: 10,
  uncollected_total: 50,
  steward_role_id: 9,
  spend_rank_max: 1,
  income_streams: [],
  debts: [],
  obligations: [],
  contributions: [],
  ledger: [],
};

const readInventory = vi.fn().mockResolvedValue([]);
function Inventory() {
  useQuery({ queryKey: ['inventory', 3], queryFn: readInventory, staleTime: Infinity });
  return null;
}

it('reads the inventory again when a collection is done', async () => {
  vi.mocked(apiFetch).mockImplementation(async () => Response.json(BOOKS));
  renderWithProviders(
    <>
      <Inventory />
      <Routes>
        <Route path="/orgs/:orgId/books" element={<OrgBooksPage />} />
      </Routes>
    </>,
    { initialEntries: ['/orgs/4/books'] }
  );
  await userEvent.click(await screen.findByRole('button', { name: 'Collect' }));
  await waitFor(() => expect(readInventory).toHaveBeenCalledTimes(1));
  await userEvent.click(screen.getByRole('button', { name: 'Dispatch a collection' }));
  await waitFor(() => expect(readInventory).toHaveBeenCalledTimes(2));
});
