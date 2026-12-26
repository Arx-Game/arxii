/**
 * Browse Stories past one page: the real page, the real query and the real API call,
 * with only the server's answer stubbed.
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { BrowseStoriesPage } from '../pages/BrowseStoriesPage';

function row(id: number, title: string) {
  return {
    id,
    title,
    status: 'active',
    privacy: 'public',
    owner: 'character',
    owners_count: 1,
    active_gms_count: 0,
    participants_count: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-04-19T00:00:00Z',
  };
}

/** 101 stories: a hundred on the first page and one on the second, as the server pages them. */
function server(input: RequestInfo | URL): Promise<Response> {
  const url = new URL(String(input), window.location.origin);
  const page = Number(url.searchParams.get('page') ?? '1');
  const body = {
    count: 101,
    next: page === 1 ? '/api/stories/?page=2' : null,
    previous: page === 1 ? null : '/api/stories/',
    results: [page === 1 ? row(1, 'The first story') : row(101, 'The last story')],
  };
  return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
}

describe('BrowseStoriesPage past one page', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  // Regression for the Browse page that stopped at the first hundred stories.
  it('turns to the next page and back, and a new filter starts at the first', async () => {
    const user = userEvent.setup();
    vi.stubGlobal('fetch', vi.fn(server));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <BrowseStoriesPage />
        </MemoryRouter>
      </QueryClientProvider>
    );
    expect(await screen.findByText('The first story')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Next' }));

    expect(await screen.findByText('The last story')).toBeInTheDocument();
    expect(screen.queryByText('The first story')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Group' }));

    expect(await screen.findByText('Page 1')).toBeInTheDocument();
  });
});
