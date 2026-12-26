/** A refused request throws the server's own reason (#5795). */
import { describe, expect, it, vi } from 'vitest';

import { createEvent, updateEvent } from './queries';
import type { EventCreateData } from './types';

const apiFetch = vi.fn();
vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
}));

const PRIVATE = 'A private event cannot be held in a publicly-listed room.';
const TAKEN = 'Another event is scheduled within 6 hours at this location.';

function refusal(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 400 });
}

const data: EventCreateData = {
  name: 'A Supper',
  location: 1,
  is_public: false,
  scheduled_real_time: '2026-08-10T20:00:00Z',
  time_phase: 'night',
};

describe('event requests that are refused', () => {
  it('says why a new event was refused', async () => {
    apiFetch.mockResolvedValue(refusal({ non_field_errors: [PRIVATE] }));
    await expect(createEvent(data)).rejects.toThrow(PRIVATE);
  });

  it('says why a change was refused when the reason comes as a list', async () => {
    apiFetch.mockResolvedValue(refusal([TAKEN]));
    await expect(updateEvent('1', {})).rejects.toThrow(TAKEN);
  });
});
