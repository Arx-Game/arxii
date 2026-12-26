/**
 * Promising action points to a tie changes what training has left (#5828).
 */

import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { vi } from 'vitest';
import { useSetTieAllocation } from '../queries';

vi.mock('../api', () => ({ setTieAllocation: vi.fn().mockResolvedValue({}) }));

describe('useSetTieAllocation', () => {
  it('has the training card read its action points again', async () => {
    const client = new QueryClient();
    client.setQueryData(['training-allocations'], { allocations: [] });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useSetTieAllocation(), { wrapper });

    result.current.mutate({ relationship_id: 1, ap_amount: 40 } as never);

    await waitFor(() =>
      expect(client.getQueryState(['training-allocations'])?.isInvalidated).toBe(true)
    );
  });
});
