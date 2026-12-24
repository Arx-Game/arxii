/** A refused evidence submission is told to the player (#5728). */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { expect, it, vi } from 'vitest';
import { toast } from 'sonner';

import { apiFetch } from '@/evennia_replacements/api';
import { useSubmitEvidenceMutation } from '../queries';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));

it('Regression for #5728: shows the reason a submission was refused', async () => {
  vi.mocked(apiFetch).mockResolvedValue(
    new Response(JSON.stringify({ detail: 'You have already submitted evidence in this case.' }), {
      status: 400,
      headers: { 'Content-Type': 'application/json' },
    })
  );
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );

  const { result } = renderHook(() => useSubmitEvidenceMutation(), { wrapper });
  result.current.mutate({ caseId: 7, manufactured: false });
  await waitFor(() => expect(result.current.isError).toBe(true));

  expect(toast.error).toHaveBeenCalledWith('You have already submitted evidence in this case.');
});
