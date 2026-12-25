/**
 * What a page does when a read fails. A restart of the server fails every read for some
 * seconds, and the pages that poll meet it first.
 */
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ErrorBoundary } from '@/components/ErrorBoundary';
import { queryClient } from '@/queryClient';
import { useRitualSessionInbox } from '@/rituals/queries';
import { useMyRosterEntriesQuery } from '@/roster/queries';

const { fetchMine, fetchInbox } = vi.hoisted(() => ({ fetchMine: vi.fn(), fetchInbox: vi.fn() }));
vi.mock('@/roster/api', async (original) => ({
  ...(await original<typeof import('@/roster/api')>()),
  fetchMyRosterEntries: fetchMine,
}));
vi.mock('@/rituals/api', async (original) => ({
  ...(await original<typeof import('@/rituals/api')>()),
  fetchRitualSessionInbox: fetchInbox,
}));
vi.mock('@/store/hooks', () => ({
  useAccount: () => ({ id: 1 }),
  useAppSelector: () => ({ id: 1 }),
}));

const NOT_THROUGH = new TypeError('Failed to fetch');

function Page() {
  const { data: names = [] } = useMyRosterEntriesQuery();
  const { data: invitations = [] } = useRitualSessionInbox();
  return (
    <p>
      Playing {names.map((entry) => entry.name).join(', ')} with {invitations.length} invitations
    </p>
  );
}

/** The header's count of invitations, which stands above every page. */
function Badge() {
  const { data } = useRitualSessionInbox({ throwOnError: false });
  return <p>{data?.length ?? 0} waiting</p>;
}

function show(page = <Page />) {
  render(
    <QueryClientProvider client={queryClient}>
      <ErrorBoundary>{page}</ErrorBoundary>
    </QueryClientProvider>
  );
}

async function readAgain() {
  await queryClient.invalidateQueries();
  await waitFor(() =>
    expect(
      queryClient
        .getQueryCache()
        .getAll()
        .map((query) => query.state.status)
    ).toContain('error')
  );
}

describe('a read that fails', () => {
  beforeEach(() => {
    queryClient.clear();
    queryClient.setDefaultOptions({ queries: { retry: false } });
    fetchMine.mockReset().mockResolvedValue([{ id: 1, name: 'Aster' }]);
    fetchInbox.mockReset().mockResolvedValue([]);
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  // Regression for #5844 and #5864: the whole page gave way to "Something went wrong".
  it.each([
    ['the list of characters', fetchMine],
    ['the ritual invitations', fetchInbox],
  ])('leaves the page as it is when %s cannot be read again', async (_what, fetch) => {
    show();
    await screen.findByText('Playing Aster with 0 invitations');

    fetch.mockRejectedValue(NOT_THROUGH);
    await readAgain();

    expect(screen.getByText('Playing Aster with 0 invitations')).toBeInTheDocument();
  });

  it('says that something went wrong when there is nothing to show', async () => {
    fetchMine.mockRejectedValue(NOT_THROUGH);
    show();
    expect(await screen.findByText('Something went wrong')).toBeInTheDocument();
  });

  it('leaves the site up when the badge has nothing to count', async () => {
    fetchInbox.mockRejectedValue(NOT_THROUGH);
    show(<Badge />);
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    expect(fetchInbox).toHaveBeenCalled();
    expect(screen.getByText('0 waiting')).toBeInTheDocument();
  });
});
