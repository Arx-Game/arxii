/**
 * #5593: the player-scoped mission hooks no longer name the tab's character in
 * the URL. `apiFetch` sends it as the `X-Character-ID` header, so every read
 * and write goes to the bare endpoint, whatever the browsing identity is.
 *
 * Mocks the transport (apiFetch) and `useBrowsingIdentity`, exercising the
 * REAL api module through the REAL hooks so the assertion covers the full
 * hook-to-URL path.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';

const apiFetch = vi.fn();
vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
}));

const useBrowsingIdentity = vi.fn();
vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => useBrowsingIdentity(),
}));

import {
  useBeat,
  useBoardPostings,
  useGroupBeat,
  useJournal,
  useOpportunities,
  usePendingInvites,
  useResolveBeat,
  useTakeBoardPosting,
} from '../queries';

function jsonResponse(body: unknown) {
  return { ok: true, status: 200, json: () => Promise.resolve(body) };
}

function wrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
}

function identity(entryId: number | null) {
  useBrowsingIdentity.mockReturnValue({ entryId, name: null, entry: null });
}

function calledUrls(): string[] {
  return apiFetch.mock.calls.map((call) => String(call[0]));
}

beforeEach(() => {
  apiFetch.mockReset();
  useBrowsingIdentity.mockReset();
});

describe('player mission reads send no entry_id (#5593)', () => {
  it('useJournal reads the bare journal URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(jsonResponse({ next: null, results: [] }));
    renderHook(() => useJournal(), { wrapper: wrapper() });
    await waitFor(() => expect(calledUrls()).toContain('/api/missions/journal/'));
    expect(calledUrls().some((u) => u.includes('entry_id'))).toBe(false);
  });

  it('usePendingInvites reads the bare URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(jsonResponse([]));
    renderHook(() => usePendingInvites(), { wrapper: wrapper() });
    await waitFor(() => expect(calledUrls()).toContain('/api/missions/journal/pending-invites/'));
  });

  it('useOpportunities reads the bare URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(jsonResponse({ here: [], nearby: [], your_organizations: [] }));
    renderHook(() => useOpportunities(), { wrapper: wrapper() });
    await waitFor(() => expect(calledUrls()).toContain('/api/missions/journal/opportunities/'));
  });

  it('useBeat reads the bare URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(jsonResponse(null));
    renderHook(() => useBeat(7, 'room'), { wrapper: wrapper() });
    await waitFor(() => expect(calledUrls()).toContain('/api/missions/journal/7/beat/'));
  });

  it('useGroupBeat reads the bare URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(jsonResponse({ group_beat: null, resolved: null }));
    renderHook(() => useGroupBeat(7, 'room'), { wrapper: wrapper() });
    await waitFor(() => expect(calledUrls()).toContain('/api/missions/journal/7/group-beat/'));
  });

  it('useBoardPostings reads the bare URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(jsonResponse({ count: 0, results: [] }));
    renderHook(() => useBoardPostings(31), { wrapper: wrapper() });
    await waitFor(() => expect(calledUrls()).toContain('/api/missions/boards/31/postings/'));
  });
});

describe('player mission mutations send no entry_id (#5593)', () => {
  it('useResolveBeat POSTs to the bare URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(
      jsonResponse({
        instance_id: 7,
        outcome_name: null,
        story_text: '',
        is_terminal: false,
        next_beat: null,
        epilogue: '',
      })
    );
    const { result } = renderHook(() => useResolveBeat(), { wrapper: wrapper() });
    await act(async () => {
      await result.current.mutateAsync({ instanceId: 7, option_id: 31 });
    });
    expect(calledUrls()).toContain('/api/missions/journal/7/resolve/');
  });

  it('useTakeBoardPosting POSTs to the bare URL', async () => {
    identity(5);
    apiFetch.mockResolvedValue(jsonResponse({ instance_id: 1, template_id: 2 }));
    const { result } = renderHook(() => useTakeBoardPosting(31), { wrapper: wrapper() });
    await act(async () => {
      await result.current.mutateAsync(2);
    });
    expect(calledUrls()).toContain('/api/missions/boards/31/take/');
    expect(calledUrls().some((u) => u.includes('entry_id'))).toBe(false);
  });
});
