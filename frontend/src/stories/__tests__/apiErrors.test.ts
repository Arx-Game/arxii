import { afterEach, expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';

import { createChapter } from '../api';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));

afterEach(() => vi.clearAllMocks());

// Regression for #6134: the form only said "Failed to create chapter".
it('gives the reason the server refused a new chapter', async () => {
  vi.mocked(apiFetch).mockResolvedValue(
    new Response(JSON.stringify({ title: ['Chapter title must be at least 3 characters'] }), {
      status: 400,
    })
  );
  await expect(createChapter({ story: 1, title: 'A' })).rejects.toThrow(
    'Chapter title must be at least 3 characters'
  );
});
