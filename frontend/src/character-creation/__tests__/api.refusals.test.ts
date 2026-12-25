/** A refused application request carries the server's own reason (#5773). */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { approveApplication, claimApplication, resubmitDraft, submitDraftForReview } from '../api';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '@/evennia_replacements/api';

const REASON = 'House Thornwood is still pending. Approve or refuse it in the admin first.';

describe('refusals', () => {
  afterEach(() => vi.mocked(apiFetch).mockReset());

  it.each([
    ['approve', () => approveApplication(1)],
    ['claim', () => claimApplication(1)],
    ['submit', () => submitDraftForReview(1, '')],
    ['resubmit', () => resubmitDraft(1)],
  ])('%s', async (_name, ask) => {
    vi.mocked(apiFetch).mockResolvedValue(
      new Response(JSON.stringify({ detail: REASON }), { status: 400 })
    );
    await expect(ask()).rejects.toThrow(REASON);
  });
});
