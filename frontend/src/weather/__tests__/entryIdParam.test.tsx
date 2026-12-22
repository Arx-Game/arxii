/**
 * #5593: the weather conditions read no longer names the tab's character in
 * the URL: `apiFetch` sends it as `X-Character-ID`. Only `room_id` is ever sent,
 * and only when a room is known.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';

const apiFetch = vi.fn();
vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
}));

vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => ({ entryId: 5, name: null, entry: null }),
}));

import { fetchWeatherConditions } from '../api';
import { useWeatherConditions } from '../queries';

function wrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
}

beforeEach(() => {
  apiFetch.mockReset();
  apiFetch.mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve({}) });
});

describe('fetchWeatherConditions (#5593)', () => {
  it('sends only room_id when a room is known', async () => {
    await fetchWeatherConditions(31);
    expect(apiFetch).toHaveBeenCalledWith('/api/weather/conditions/?room_id=31');
  });

  it('sends no parameter on the no-room path', async () => {
    await fetchWeatherConditions(null);
    expect(apiFetch).toHaveBeenCalledWith('/api/weather/conditions/');
  });
});

describe('useWeatherConditions (#5593)', () => {
  it('reads the bare URL on the fallback path', async () => {
    renderHook(() => useWeatherConditions(null, { fallbackToSelection: true }), {
      wrapper: wrapper(),
    });
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith('/api/weather/conditions/'));
  });

  it('stays disabled with no room and no fallback', () => {
    renderHook(() => useWeatherConditions(null), { wrapper: wrapper() });
    expect(apiFetch).not.toHaveBeenCalled();
  });
});
