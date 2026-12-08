/**
 * Regression for #5403.
 *
 * The tether list asked for the sheet as a tie's target too. The relationships endpoint
 * lists only the caller's own sides, so that request returned plain ties, and the sheet
 * page then asked for tether detail on one and crashed.
 */
import { describe, expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';

import { getMyTetherBonds } from '../api';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));

describe('getMyTetherBonds', () => {
  it('asks only for the tethers of the sides this character holds', async () => {
    vi.mocked(apiFetch).mockResolvedValue({
      ok: true,
      json: async () => ({ results: [{ id: 7, target_name: 'Aria' }] }),
    } as Response);

    const bonds = await getMyTetherBonds(10);

    expect(vi.mocked(apiFetch).mock.calls.map(([url]) => url)).toEqual([
      '/api/relationships/relationships/?is_soul_tether=true&page_size=100&source=10',
    ]);
    expect(bonds).toEqual([{ relationship_id: 7, bonded_character_name: 'Aria' }]);
  });
});
