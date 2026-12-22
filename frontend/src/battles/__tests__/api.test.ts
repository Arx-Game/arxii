import { describe, expect, it, vi, beforeEach } from 'vitest';

const apiFetch = vi.fn();
vi.mock('@/evennia_replacements/api', () => ({ apiFetch: (...a: unknown[]) => apiFetch(...a) }));

import { fetchBattleDetail, fetchBattlesForScene } from '../api';

describe('battles api (#5290)', () => {
  beforeEach(() => {
    apiFetch.mockReset();
    apiFetch.mockResolvedValue({ ok: true, json: async () => ({}) });
  });

  it("the battle reads carry no character of their own (apiFetch sends the tab's)", async () => {
    await fetchBattleDetail(7);
    await fetchBattlesForScene(3);
    expect(apiFetch.mock.calls[0]).toEqual(['/api/battles/7/']);
    expect(apiFetch.mock.calls[1]).toEqual(['/api/battles/?scene=3']);
  });
});
