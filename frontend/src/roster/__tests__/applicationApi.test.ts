/** Applying for a roster character and withdrawing: what the player is told (#5751). */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { postRosterApplication, postWithdrawApplication } from '../api';

const mockFetch = vi.fn();
vi.stubGlobal('fetch', mockFetch);

/** A response whose body is what the endpoint sends, checked against the running server. */
function answer(status: number, body: string): Response {
  return new Response(body, { status, headers: { 'Content-Type': 'application/json' } });
}

describe('postRosterApplication', () => {
  beforeEach(() => mockFetch.mockReset());

  // Regression for #5751. A fixed line with an internal number hid the server's reason.
  it.each([
    [
      400,
      '{"application_text":["Ensure this field has at least 50 characters."]}',
      'Ensure this field has at least 50 characters.',
    ],
    [
      400,
      '{"code":["slots_full"],"message":["All your character slots are in use; withdraw a pending application."]}',
      'All your character slots are in use; withdraw a pending application.',
    ],
    [
      403,
      '{"detail":"Email verification required before applying for characters."}',
      'Email verification required before applying for characters.',
    ],
  ])('says why with a %i of %s', async (status, body, reason) => {
    mockFetch.mockResolvedValue(answer(status, body));
    await expect(postRosterApplication(7, 'text')).rejects.toThrow(new Error(reason));
  });

  // Regression for #5751. An answer with no reason names no internal number.
  it('falls back to a plain line when the answer holds no reason', async () => {
    mockFetch.mockResolvedValue(answer(502, '<html>Bad gateway</html>'));
    await expect(postRosterApplication(7, 'text')).rejects.toThrow(
      new Error('Could not send the application.')
    );
  });
});

describe('postWithdrawApplication', () => {
  beforeEach(() => mockFetch.mockReset());

  // Regression for #5751. No request withdrew an application.
  it('withdraws by the application, and passes on a refusal', async () => {
    mockFetch.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await postWithdrawApplication(9);
    expect(mockFetch).toHaveBeenCalledWith(
      `${window.location.origin}/api/roster/applications/9/withdraw/`,
      expect.objectContaining({ method: 'POST' })
    );

    const reason = 'Only a pending application can be withdrawn. This one is approved.';
    mockFetch.mockResolvedValueOnce(answer(400, JSON.stringify({ detail: reason })));
    await expect(postWithdrawApplication(9)).rejects.toThrow(new Error(reason));
  });
});
