/**
 * The journal reads and writes ask the server for the exact path, query, header and body it
 * serves (#5381): entries about a like or a struggle at `/api/quirks/journals/`, and the
 * entries about one goal at `/api/goals/journals/?goal=`.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '@/evennia_replacements/api';
import { fetchGoalJournals } from '@/goals/api';
import {
  createQuirk,
  createQuirkJournalEntry,
  deleteQuirk,
  fetchQuirkJournals,
  fetchTaggedChecks,
  updateQuirk,
  updateTaggedCheckNote,
} from './api';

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
    // The character comes in `?character_sheet=`; record it apart from the rest of the url.
    const parsed = new URL(String(url), 'http://arx.test');
    const character = parsed.searchParams.get('character_sheet') ?? undefined;
    parsed.searchParams.delete('character_sheet');
    sent.push({
      url: `${parsed.pathname}${parsed.search}`,
      method: options?.method ?? 'GET',
      character,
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

describe("a character's own likes and struggles, and their record", () => {
  beforeEach(() => {
    sent.length = 0;
    vi.mocked(apiFetch).mockReset();
  });

  it('writes, changes and deletes a quirk as the acting character', async () => {
    answer({ id: 7 });

    await createQuirk(42, { kind: 'like', name: 'Risking herself', description: '' });
    await updateQuirk(42, 7, { status: 'hidden' });
    await deleteQuirk(42, 7);

    expect(sent).toEqual([
      {
        url: '/api/quirks/my-quirks/',
        method: 'POST',
        character: '42',
        body: { kind: 'like', name: 'Risking herself', description: '' },
      },
      {
        url: '/api/quirks/my-quirks/7/',
        method: 'PATCH',
        character: '42',
        body: { status: 'hidden' },
      },
      { url: '/api/quirks/my-quirks/7/', method: 'DELETE', character: '42', body: undefined },
    ]);
  });

  it("throws the server's sentence when a delete is refused", async () => {
    answer({ detail: 'This like has a record on it.' }, { ok: false, status: 400 });

    await expect(deleteQuirk(42, 7)).rejects.toThrow('This like has a record on it.');
  });

  it("reads one entry's record and writes the note on one use", async () => {
    answer({ count: 0, next: null, previous: null, results: [] });

    await fetchTaggedChecks(42, { quirk: 7 });
    await fetchTaggedChecks(42, { goal: 3 });
    await updateTaggedCheckNote(42, 91, 'Hated it.');

    expect(sent).toEqual([
      {
        url: '/api/quirks/tagged-checks/?quirk=7&page_size=100',
        method: 'GET',
        character: '42',
        body: undefined,
      },
      {
        url: '/api/quirks/tagged-checks/?goal=3&page_size=100',
        method: 'GET',
        character: '42',
        body: undefined,
      },
      {
        url: '/api/quirks/tagged-checks/91/',
        method: 'PATCH',
        character: '42',
        body: { note: 'Hated it.' },
      },
    ]);
  });
});
