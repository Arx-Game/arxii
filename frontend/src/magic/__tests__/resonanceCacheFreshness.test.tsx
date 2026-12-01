/**
 * Regression for #5363. The anima ritual's resonance choices and the cast's burn preview were
 * cached under keys of their own, so the invalidation every other resonance-changing action
 * runs (`magicKeys.characterResonanceList()`) never reached them. These tests drive the real hooks
 * with the app's real cache settings and a scripted server.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor, act } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';
import { useAnimaRitualChoices } from '@/rituals/queries';
import { usePullBurnPreview, useRespondToEntryFlourish } from '../queries';
import type { PullPreviewRequest } from '../types';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));

const mockApiFetch = vi.mocked(apiFetch);

function json(body: unknown): Response {
  return { ok: true, json: () => Promise.resolve(body) } as Response;
}

function makeClient() {
  // The same stale time the app sets in queryClient.ts: nothing refetches by itself for minutes.
  return new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 1000 * 60 * 5 } },
  });
}

function wrapperFor(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

function choicesBody(primalNames: string[]) {
  return {
    primal: primalNames.map((name, i) => ({ id: i + 1, name, affinity_name: 'Primal' })),
    outward: [],
    primal_pick: null,
    outward_pick: null,
    locked: false,
    attunement: { anima_cost: 0, resonance_cost: 0, ap_cost: 0, check_type_name: null },
  };
}

describe('resonance caches are refreshed by every resonance-changing action', () => {
  beforeEach(() => mockApiFetch.mockReset());

  it('re-reads the anima ritual choices after a resonance is granted elsewhere', async () => {
    const client = makeClient();
    const wrapper = wrapperFor(client);
    mockApiFetch.mockImplementation((url: string) => {
      if (String(url).includes('/anima-ritual/resonances/')) {
        const calls = mockApiFetch.mock.calls.filter(([u]) =>
          String(u).includes('/anima-ritual/resonances/')
        ).length;
        return Promise.resolve(json(choicesBody(calls === 1 ? ['Thrill'] : ['Thrill', 'Hunger'])));
      }
      return Promise.resolve(json({}));
    });

    const choices = renderHook(() => useAnimaRitualChoices(12), { wrapper });
    await waitFor(() => expect(choices.result.current.data?.primal).toHaveLength(1));

    const respond = renderHook(() => useRespondToEntryFlourish(12), { wrapper });
    await act(async () => {
      await respond.result.current.mutateAsync({} as never);
    });

    await waitFor(() => expect(choices.result.current.data?.primal).toHaveLength(2));
  });

  it('re-reads the burn preview after a resonance is spent or granted', async () => {
    const client = makeClient();
    const wrapper = wrapperFor(client);
    const request = {
      character_sheet_id: 12,
      tier: 1,
      thread_ids: [4],
      technique_id: 9,
      burn_resonance_id: 2,
    } as PullPreviewRequest;
    let previews = 0;
    mockApiFetch.mockImplementation((url: string) => {
      if (String(url).includes('pull-preview')) {
        previews += 1;
        return Promise.resolve(json({ burn: { ceiling: previews === 1 ? 5 : 2 } }));
      }
      return Promise.resolve(json({}));
    });

    const preview = renderHook(() => usePullBurnPreview(request), { wrapper });
    await waitFor(() => expect(preview.result.current.data).toBeDefined());

    const respond = renderHook(() => useRespondToEntryFlourish(12), { wrapper });
    await act(async () => {
      await respond.result.current.mutateAsync({} as never);
    });

    await waitFor(() => expect(previews).toBe(2));
  });
});
