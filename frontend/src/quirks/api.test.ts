/**
 * The journal reads and writes ask the server for the exact path, query, header and body it
 * serves (#5381): entries about a like or a struggle at `/api/quirks/journals/`, and the
 * entries about one goal at `/api/goals/journals/?goal=`.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '@/evennia_replacements/api';
import { fetchGoalJournals } from '@/goals/api';
import { createQuirkJournalEntry, fetchQuirkJournals } from './api';

vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: vi.fn(),
}));

interface Sent {
  url: string;
  method: string;
  character: string | undefined;
  body: unknown;
}

const sent: Sent[] = [];

function answer(body: unknown, init: { ok?: boolean; status?: number } = {}): void {
  vi.mocked(apiFetch).mockImplementation(async (url, options) => {
    const headers = (options?.headers ?? {}) as Record<string, string>;
    sent.push({
      url: String(url),
      method: options?.method ?? 'GET',
      character: headers['X-Character-ID'],
      body: options?.body ? JSON.parse(String(options.body)) : undefined,
    });
    return {
      ok: init.ok ?? true,
      status: init.status ?? 200,
      json: async () => body,
    } as Response;
  });
}

describe('journal entries about a like or a struggle', () => {
  beforeEach(() => {
    sent.length = 0;
    vi.mocked(apiFetch).mockReset();
  });

  it("reads the character's entries with no filter", async () => {
    answer({ count: 0, next: null, previous: null, results: [] });

    await fetchQuirkJournals(42);

    expect(sent).toEqual([
      { url: '/api/quirks/journals/', method: 'GET', character: '42', body: undefined },
    ]);
  });

  it('reads the entries about one quirk, one kind and one page', async () => {
    answer({ count: 0, next: null, previous: null, results: [] });

    await fetchQuirkJournals(42, { quirk: 7 });
    await fetchQuirkJournals(42, { kind: 'struggle', page: 2 });

    expect(sent.map((request) => request.url)).toEqual([
      '/api/quirks/journals/?quirk=7',
      '/api/quirks/journals/?kind=struggle&page=2',
    ]);
  });

  it('writes an entry about a quirk as the acting character', async () => {
    const entry = { id: 3, quirk: 7, title: 'A room that turned', xp_awarded: 1 };
    answer(entry);

    const written = await createQuirkJournalEntry(42, {
      quirk: 7,
      title: 'A room that turned',
      content: 'They all looked.',
      is_public: true,
    });

    expect(written).toEqual(entry);
    expect(sent).toEqual([
      {
        url: '/api/quirks/journals/',
        method: 'POST',
        character: '42',
        body: {
          quirk: 7,
          title: 'A room that turned',
          content: 'They all looked.',
          is_public: true,
        },
      },
    ]);
  });

  it("throws the server's own sentence when a write is refused", async () => {
    answer({ detail: 'No such like or struggle found.' }, { ok: false, status: 400 });

    await expect(
      createQuirkJournalEntry(42, { quirk: 99, title: 'Lost', content: 'No.' })
    ).rejects.toThrow('No such like or struggle found.');
  });
});

describe('journal entries about a goal', () => {
  beforeEach(() => {
    sent.length = 0;
    vi.mocked(apiFetch).mockReset();
  });

  it("reads every entry, or the entries about one goal, as the acting character's own", async () => {
    answer([]);

    await fetchGoalJournals(42);
    await fetchGoalJournals(42, 5);

    expect(sent.map((request) => [request.url, request.character])).toEqual([
      ['/api/goals/journals/', '42'],
      ['/api/goals/journals/?goal=5', '42'],
    ]);
  });
});
