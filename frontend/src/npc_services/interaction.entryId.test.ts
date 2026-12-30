/**
 * #5593: the NPC interaction client no longer names the acting character in
 * the body: `apiFetch` sends the tab's character as `X-Character-ID`.
 */
import { vi } from 'vitest';

const apiFetch = vi.fn();
vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
}));

import { endInteraction, resolveOffer, startInteraction } from './interaction';

function sentBody(callIndex = 0): Record<string, unknown> {
  const init = apiFetch.mock.calls[callIndex][1] as { body: string };
  return JSON.parse(init.body) as Record<string, unknown>;
}

beforeEach(() => {
  apiFetch.mockReset();
  apiFetch.mockResolvedValue({ ok: true, status: 200, json: () => Promise.resolve({}) });
});

describe('interaction client bodies (#5593)', () => {
  it('startInteraction sends only the role', async () => {
    await startInteraction(12);
    expect(apiFetch).toHaveBeenCalledWith(
      '/api/npc-services/interactions/start/',
      expect.anything()
    );
    expect(sentBody()).toEqual({ role_id: 12 });
  });

  it('resolveOffer sends only the offer', async () => {
    await resolveOffer(44);
    expect(sentBody(0)).toEqual({ offer_id: 44, acknowledge_risk: false });
  });

  it('endInteraction sends an empty body', async () => {
    await endInteraction();
    expect(sentBody(0)).toEqual({});
  });
});
