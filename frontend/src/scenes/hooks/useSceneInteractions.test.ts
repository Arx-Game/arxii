import { renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement, type ReactNode } from 'react';
import type { InteractionWsPayload } from '@/hooks/types';

vi.mock('../queries', () => ({
  fetchInteractions: vi.fn(),
}));

const lostFrame = {
  id: 901,
  persona: { id: 18, name: 'Tehom', thumbnail_url: '' },
  mode: 'pose',
  timestamp: '2026-09-15T02:01:00Z',
  scene_id: 4,
  place_id: null,
  place_name: null,
  receiver_persona_ids: [],
  target_persona_ids: [],
} as unknown as InteractionWsPayload;

vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({
      game: { active: 'Aria', sessions: { Aria: { sceneInteractions: [lostFrame] } } },
      auth: { account: { id: 1 } },
    })
  ),
}));

import { fetchInteractions } from '../queries';
import { useSceneInteractions } from './useSceneInteractions';

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return createElement(QueryClientProvider, { client }, children);
}

describe('a stored scene row whose text this tab let go (#5482)', () => {
  beforeEach(() => vi.mocked(fetchInteractions).mockReset());

  // Regression for #5482: the row rendered with no text. It is read from the scene's REST
  // history instead, so the feed shows it only with its text.
  it('is read again from the scene history and shown with its text', async () => {
    const restRow = {
      id: 901,
      content: 'stops at the edge of the plaza.',
      timestamp: '2026-09-15T02:01:00Z',
    };
    vi.mocked(fetchInteractions)
      .mockResolvedValueOnce({ results: [] })
      .mockResolvedValue({ results: [restRow] });

    const { result } = renderHook(() => useSceneInteractions('4'), { wrapper });

    expect(result.current.allInteractions).toEqual([]);
    await waitFor(() =>
      expect(result.current.allInteractions.map((row) => row.content)).toEqual([
        'stops at the edge of the plaza.',
      ])
    );
    expect(fetchInteractions).toHaveBeenCalledTimes(2);
  });
});
