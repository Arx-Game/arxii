import { vi } from 'vitest';

vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: vi.fn(),
}));

import { apiFetch } from '@/evennia_replacements/api';
import {
  fetchAvailableActions,
  createActionRequest,
  fetchPendingRequests,
  respondToRequest,
  fetchPlaces,
  joinPlace,
  leavePlace,
  castTechnique,
} from './actionQueries';

function mockOkResponse(data: unknown) {
  return { ok: true, json: () => Promise.resolve(data) } as Response;
}

function mockErrorResponse() {
  return { ok: false } as Response;
}

describe('actionQueries', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('fetchAvailableActions', () => {
    it('calls unified actions endpoint with characterId', async () => {
      const mockData = { count: 0, next: null, previous: null, results: [] };
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse(mockData));

      const result = await fetchAvailableActions(42);

      expect(apiFetch).toHaveBeenCalledWith('/api/actions/characters/42/available/?page_size=100');
      expect(result).toEqual(mockData);
    });

    it('reads the pages past the first', async () => {
      // Regression for #5996. An entry past the hundredth was never read.
      vi.mocked(apiFetch)
        .mockResolvedValueOnce(
          mockOkResponse({
            count: 101,
            next: 'http://api.test/api/actions/characters/42/available/?page=2&page_size=100',
            previous: null,
            results: ['first'],
          })
        )
        .mockResolvedValueOnce(
          mockOkResponse({ count: 101, next: null, previous: 'page 1', results: ['last'] })
        );

      const result = await fetchAvailableActions(42);

      expect(apiFetch).toHaveBeenLastCalledWith(
        '/api/actions/characters/42/available/?page=2&page_size=100'
      );
      expect(result).toEqual({
        count: 2,
        next: null,
        previous: null,
        results: ['first', 'last'],
      });
    });

    it('throws on error response', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockErrorResponse());

      await expect(fetchAvailableActions(42)).rejects.toThrow('Failed to load available actions');
    });
  });

  describe('createActionRequest', () => {
    it('sends POST to /api/action-requests/ with correct body shape', async () => {
      const responseData = { status: 'pending', request_id: 5 };
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse(responseData));

      const body = { action_key: 'intimidate', target_persona_id: 3 };
      const result = await createActionRequest('42', body);

      expect(apiFetch).toHaveBeenCalledWith('/api/action-requests/', {
        method: 'POST',
        body: JSON.stringify({
          scene: 42,
          action_key: 'intimidate',
          target_persona: 3,
        }),
      });
      expect(result).toEqual(responseData);
    });

    it('sends the persona-menu body the server requires, initiator included', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse({ status: 'resolved' }));

      await createActionRequest('1', {
        action_key: 'persuade',
        target_persona_id: 7,
        initiator_persona: 33,
      });

      const [, init] = vi.mocked(apiFetch).mock.calls[0];
      expect(JSON.parse(init?.body as string)).toEqual({
        scene: 1,
        action_key: 'persuade',
        target_persona: 7,
        initiator_persona: 33,
      });
    });

    it('omits target_persona when target_persona_id is undefined', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse({ status: 'pending' }));

      await createActionRequest('42', { action_key: 'perform' });

      expect(apiFetch).toHaveBeenCalledWith('/api/action-requests/', {
        method: 'POST',
        body: JSON.stringify({
          scene: 42,
          action_key: 'perform',
        }),
      });
    });

    it('throws the fallback message when the error response has no detail', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockErrorResponse());

      await expect(createActionRequest('42', { action_key: 'x' })).rejects.toThrow(
        'Failed to perform action'
      );
    });

    it('surfaces the backend detail on a 400 (#2183: e.g. "already in the fight")', async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        ok: false,
        json: () => Promise.resolve({ detail: "You're already in the fight." }),
      } as Response);

      await expect(createActionRequest('42', { action_key: 'enter_combat' })).rejects.toThrow(
        "You're already in the fight."
      );
    });

    it('sends target_persona_ids array when multi-target body provided', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse({ status: 'pending' }));

      await createActionRequest('42', { action_key: 'sweep', target_persona_ids: [3, 7, 11] });

      expect(apiFetch).toHaveBeenCalledWith('/api/action-requests/', {
        method: 'POST',
        body: JSON.stringify({
          scene: 42,
          action_key: 'sweep',
          target_persona_ids: [3, 7, 11],
        }),
      });
    });

    it('omits target_persona_ids when array is empty', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse({ status: 'pending' }));

      await createActionRequest('42', { action_key: 'sweep', target_persona_ids: [] });

      const call = vi.mocked(apiFetch).mock.calls[0];
      const body = JSON.parse((call[1] as { body: string }).body);
      expect(body).not.toHaveProperty('target_persona_ids');
    });
  });

  describe('respondToRequest', () => {
    it('sends target_persona_id in body when provided (per-target consent)', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse({ status: 'resolved' }));

      await respondToRequest('42', 7, { accept: true, target_persona_id: 55 });

      expect(apiFetch).toHaveBeenCalledWith('/api/action-requests/7/respond/', {
        method: 'POST',
        body: JSON.stringify({ decision: 'accept', target_persona_id: 55 }),
      });
    });

    it('omits target_persona_id when not provided', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse({ status: 'resolved' }));

      await respondToRequest('42', 7, { accept: true });

      const call = vi.mocked(apiFetch).mock.calls[0];
      const body = JSON.parse((call[1] as { body: string }).body);
      expect(body).not.toHaveProperty('target_persona_id');
    });
  });

  describe('fetchPendingRequests', () => {
    it('asks only for requests addressed to the viewer (role=incoming)', async () => {
      const mockData = { results: [] };
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse(mockData));

      const result = await fetchPendingRequests('42');

      expect(apiFetch).toHaveBeenCalledWith(
        '/api/action-requests/?scene=42&status=pending&role=incoming'
      );
      expect(result).toEqual(mockData);
    });

    it('throws on error response', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockErrorResponse());

      await expect(fetchPendingRequests('42')).rejects.toThrow('Failed to load pending requests');
    });
  });

  describe('respondToRequest', () => {
    it('sends POST with decision=accept and the chosen difficulty band', async () => {
      const responseData = { status: 'resolved' };
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse(responseData));

      const result = await respondToRequest('42', 7, {
        accept: true,
        difficulty: 'easy',
      });

      // #1275: the defender's plausibility band is now forwarded (it was
      // previously accepted by this function but silently dropped).
      expect(apiFetch).toHaveBeenCalledWith('/api/action-requests/7/respond/', {
        method: 'POST',
        body: JSON.stringify({ decision: 'accept', difficulty: 'easy' }),
      });
      expect(result).toEqual(responseData);
    });

    it('sends decision=deny for accept: false', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse({ status: 'resolved' }));

      await respondToRequest('42', 7, { accept: false });

      expect(apiFetch).toHaveBeenCalledWith('/api/action-requests/7/respond/', {
        method: 'POST',
        body: JSON.stringify({ decision: 'deny' }),
      });
    });

    it('throws on error response', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockErrorResponse());

      await expect(respondToRequest('42', 7, { accept: true })).rejects.toThrow(
        'Failed to respond to action request'
      );
    });

    it('Regression for #5363: carries the refusal the server wrote and its status', async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        ok: false,
        status: 404,
        json: () => Promise.resolve({ detail: 'That offer has ended.' }),
      } as Response);

      await expect(respondToRequest('42', 7, { accept: true })).rejects.toMatchObject({
        message: 'That offer has ended.',
        status: 404,
      });
    });
  });

  describe('fetchPlaces', () => {
    it('calls correct URL with room filter', async () => {
      const mockData = {
        results: [{ id: 1, name: 'Tavern', description: 'A cozy tavern' }],
      };
      vi.mocked(apiFetch).mockResolvedValue(mockOkResponse(mockData));

      const result = await fetchPlaces('42');

      expect(apiFetch).toHaveBeenCalledWith('/api/places/?room=42');
      expect(result).toEqual(mockData);
    });

    it('throws on error response', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockErrorResponse());

      await expect(fetchPlaces('42')).rejects.toThrow('Failed to load places');
    });
  });

  describe('joinPlace', () => {
    it('sends POST to correct URL', async () => {
      vi.mocked(apiFetch).mockResolvedValue({ ok: true } as Response);

      await joinPlace('42', 5);

      expect(apiFetch).toHaveBeenCalledWith('/api/places/5/join/', {
        method: 'POST',
      });
    });

    it('throws on error response', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockErrorResponse());

      await expect(joinPlace('42', 5)).rejects.toThrow('Failed to join place');
    });

    // Regression for #5774: the server's words were dropped.
    it("throws the server's own refusal", async () => {
      vi.mocked(apiFetch).mockResolvedValue(
        new Response(JSON.stringify({ detail: "'The Long Table' not found." }), { status: 400 })
      );

      await expect(joinPlace('42', 5)).rejects.toThrow("'The Long Table' not found.");
    });
  });

  describe('leavePlace', () => {
    it('sends POST to correct URL', async () => {
      vi.mocked(apiFetch).mockResolvedValue({ ok: true } as Response);

      await leavePlace('42', 5);

      expect(apiFetch).toHaveBeenCalledWith('/api/places/5/leave/', {
        method: 'POST',
      });
    });

    it('throws on error response', async () => {
      vi.mocked(apiFetch).mockResolvedValue(mockErrorResponse());

      await expect(leavePlace('42', 5)).rejects.toThrow('Failed to leave place');
    });
  });

  describe('castTechnique', () => {
    it('surfaces the backend detail on a 400', async () => {
      vi.mocked(apiFetch).mockResolvedValue({
        ok: false,
        json: () => Promise.resolve({ detail: 'You cannot afford that pull.' }),
      } as Response);

      await expect(castTechnique('1', { initiator_persona: 1, technique_id: 2 })).rejects.toThrow(
        'You cannot afford that pull.'
      );
    });
  });
});
