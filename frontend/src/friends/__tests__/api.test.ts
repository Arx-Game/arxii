/**
 * Regression for #5403.
 *
 * The friend calls went to /api/scenes/friends/, which the server does not have. The route
 * is registered at /api/friends/ (see the generated API paths).
 */
import { describe, expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';
import type { paths } from '@/generated/api';

import { addFriend, listFriends, removeFriend } from '../api';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));

const LIST: keyof paths = '/api/friends/';

describe('friends api', () => {
  it('calls the route the server registers', async () => {
    vi.mocked(apiFetch).mockResolvedValue({ ok: true, json: async () => ({}) } as Response);

    await listFriends();
    await addFriend({ viewer: 1, friend: 2 });
    await removeFriend(3);

    expect(vi.mocked(apiFetch).mock.calls.map(([url]) => url)).toEqual([LIST, LIST, `${LIST}3/`]);
  });
});
