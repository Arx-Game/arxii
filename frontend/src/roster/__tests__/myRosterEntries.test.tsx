/**
 * The account's own characters are read again whenever a connection closes, so a restart of
 * the server asks for them while nothing answers.
 */
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';

import { ErrorBoundary } from '@/components/ErrorBoundary';
import { useMyRosterEntriesQuery } from '../queries';

const { fetchMine } = vi.hoisted(() => ({ fetchMine: vi.fn() }));
vi.mock('../api', async (original) => ({
  ...(await original<typeof import('../api')>()),
  fetchMyRosterEntries: fetchMine,
}));
vi.mock('@/store/hooks', () => ({ useAccount: () => ({ id: 1 }) }));

function Names() {
  const { data = [] } = useMyRosterEntriesQuery();
  return <p>Playing {data.map((entry) => entry.name).join(', ')}</p>;
}

function show(): QueryClient {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ErrorBoundary>
        <Names />
      </ErrorBoundary>
    </QueryClientProvider>
  );
  return client;
}

describe('useMyRosterEntriesQuery', () => {
  // Regression for #5844: the whole page gave way to "Something went wrong".
  it('keeps the characters on the screen when a later read fails', async () => {
    fetchMine.mockResolvedValueOnce([{ id: 1, name: 'Aster' }]);
    const client = show();
    await screen.findByText('Playing Aster');

    fetchMine.mockRejectedValueOnce(new Error('Failed to load characters'));
    await client.invalidateQueries({ queryKey: ['my-roster-entries'] });

    await waitFor(() => expect(client.getQueryState(['my-roster-entries'])?.status).toBe('error'));
    expect(screen.getByText('Playing Aster')).toBeInTheDocument();
  });

  it('says that something went wrong when there is nothing to show', async () => {
    fetchMine.mockRejectedValue(new Error('Failed to load characters'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    show();
    expect(await screen.findByText('Something went wrong')).toBeInTheDocument();
  });
});
