/**
 * The app's own query client, while the server restarts under an open page. The panel is the
 * fight's real resonance budget; only the network answers for the server.
 */
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ResonanceBudget } from '@/combat/sections/ResonanceBudget';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { magicKeys } from '@/magic/queries';
import { queryClient } from './queryClient';

const FLAME = {
  id: 1,
  character_sheet: 10,
  resonance: 5,
  resonance_name: 'Flame',
  resonance_detail: { id: 5, name: 'Flame' },
  balance: 3,
  lifetime_earned: 10,
  claimed_at: '2026-01-01T00:00:00Z',
};

function show() {
  render(
    <QueryClientProvider client={queryClient}>
      <ErrorBoundary>
        <ResonanceBudget characterSheetId={10} />
      </ErrorBoundary>
    </QueryClientProvider>
  );
}

const key = [...magicKeys.characterResonanceList(), 10];

afterEach(() => {
  queryClient.clear();
  vi.unstubAllGlobals();
});

describe('a page that is open while the server restarts', () => {
  // Regression for the game page that gave way to "Something went wrong" during a restart.
  it('stays when a later read fails', async () => {
    const answer = vi.fn(async () => Response.json([FLAME]));
    vi.stubGlobal('fetch', answer);
    show();
    await screen.findByText('Flame');

    answer.mockImplementation(async () => new Response('', { status: 502 }));
    queryClient.setQueryDefaults(key, { retry: false });
    await queryClient.invalidateQueries({ queryKey: key });

    await waitFor(() => expect(queryClient.getQueryState(key)?.status).toBe('error'));
    expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
    // The panel says so in its own place, and the rest of the page stays.
    expect(screen.getByText('Failed to load resonances.')).toBeInTheDocument();
  });

  it('says that something went wrong when it has nothing to show', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('', { status: 502 }))
    );
    queryClient.setQueryDefaults(key, { retry: false });
    show();
    expect(await screen.findByText('Something went wrong')).toBeInTheDocument();
  });
});
