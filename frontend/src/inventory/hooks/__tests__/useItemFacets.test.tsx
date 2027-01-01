import { act, renderHook } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { expect, it, vi } from 'vitest';
import { useCraftAttachFacet, useRemoveItemFacet } from '../useItemFacets';
import { useRemoveAccent } from '../useItemLifecycle';

vi.mock('../../api');

it.each([
  ['a symbol added', () => useCraftAttachFacet(1)],
  ['a symbol removed', () => useRemoveItemFacet(1)],
  ['an accent removed', () => useRemoveAccent()],
])('%s refreshes the outfit cards', async (_name, hook) => {
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, 'invalidateQueries');
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(hook as () => { mutateAsync: (v: never) => Promise<unknown> }, {
    wrapper,
  });
  await act(() => result.current.mutateAsync({} as never));
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['outfits'] });
});
