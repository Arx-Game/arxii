/** The GM's story pages hold where the story stands, so what moves it reloads them (#5764). */

import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';
import type { ReactNode } from 'react';
import { storiesKeys, useMarkBeat, useResolveEpisode } from '../queries';

vi.mock('../api', () => ({
  resolveEpisode: vi.fn().mockResolvedValue({}),
  markBeat: vi.fn().mockResolvedValue({}),
}));

function clientWithAStoryPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(storiesKeys.story(5), { id: 5 });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

describe('story pages after the story moves', () => {
  it('reloads after an episode is resolved', async () => {
    const { client, wrapper } = clientWithAStoryPage();
    const { result } = renderHook(() => useResolveEpisode(), { wrapper });
    result.current.mutate({ episodeId: 1, storyId: 5 });
    await waitFor(() =>
      expect(client.getQueryState(storiesKeys.story(5))?.isInvalidated).toBe(true)
    );
  });

  it('reloads after a beat is marked', async () => {
    const { client, wrapper } = clientWithAStoryPage();
    const { result } = renderHook(() => useMarkBeat(), { wrapper });
    result.current.mutate({ beatId: 1, storyId: 5, outcome: 'success' });
    await waitFor(() =>
      expect(client.getQueryState(storiesKeys.story(5))?.isInvalidated).toBe(true)
    );
  });
});
