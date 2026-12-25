/**
 * The page faults of #5796: journals, story messages, mail and boards.
 *
 * Each test renders the real component or hook and fakes only the network, so what is
 * asserted is what the player sees or what the page asks the server for.
 */
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Toaster } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useBoardForOrgQuery } from '@/boards/queries';
import { AttentionBand } from '@/home/hall/AttentionBand';
import { JournalRow } from '@/journals/components/JournalRow';
import { JournalsPage } from '@/journals/pages/JournalsPage';
import { ComposeMailForm } from '@/mail/components/ComposeMailForm';
import { MessagesSection } from '@/narrative/components/MessagesSection';
import { UnreadNarrativeBadge } from '@/narrative/components/UnreadNarrativeBadge';
import type { MyRosterEntry } from '@/roster/types';
import { setAccount } from '@/store/authSlice';
import { clearBrowsingIdentity, setBrowsingIdentity } from '@/store/gameSlice';
import { store } from '@/store/store';
import { renderWithProviders } from '@/test/utils/renderWithProviders';

type Handler = (url: URL, init?: RequestInit) => unknown;

/** Every request the page made, as path and query. */
let asked: string[] = [];

/** Fake the server: `answer` returns the JSON body, or a `Response` for a refusal. */
function serve(answer: Handler) {
  asked = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = new URL(input, window.location.origin);
      asked.push(url.pathname + url.search);
      const body = answer(url, init);
      if (body instanceof Response) return body;
      return new Response(JSON.stringify(body ?? emptyPage()), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    })
  );
}

const emptyPage = () => ({ count: 0, next: null, previous: null, results: [] });

const character = (id: number, name: string, characterId: number) =>
  ({
    id,
    name,
    character_id: characterId,
    primary_persona_id: id,
    active_persona_id: id,
    unread_narrative_count: 3,
  }) as MyRosterEntry;

const anna = character(1, 'Anna', 101);
const bea = character(2, 'Bea', 102);

function play(entry: MyRosterEntry) {
  act(() => {
    store.dispatch(setBrowsingIdentity(entry.id));
  });
}

beforeEach(() => {
  store.dispatch(setAccount({ id: 1, is_staff: false } as never));
  store.dispatch(setBrowsingIdentity(anna.id));
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => {
    store.dispatch(setAccount(null));
    store.dispatch(clearBrowsingIdentity());
  });
});

const journalEntry = (over: Record<string, unknown>) => ({
  id: 3,
  author: 101,
  author_name: 'Anna',
  title: 'The quay',
  body: 'The cog is in.',
  kind: 'entry',
  is_public: true,
  response_type: null,
  parent: null,
  created_at: '2026-09-17T10:00:00Z',
  tags: [],
  response_count: 0,
  posthumous_override: 'inherit',
  revealed_at: null,
  about: null,
  about_persona: null,
  about_name: null,
  author_persona_id: 9,
  ic_timestamp_display: null,
  can_retort: false,
  is_own: false,
  responses: [],
  ...over,
});

describe('journals', () => {
  // Regression for #5796.
  it('offers no Edit on the reader’s own Praise', () => {
    serve(() => undefined);
    const praise = journalEntry({ is_own: true, response_type: 'praise', parent: 2 });
    renderWithProviders(
      <JournalRow
        entry={praise as never}
        open
        onToggle={vi.fn()}
        viewer={{ sheetId: 101, personaId: 1, isStaff: false }}
      />
    );

    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
  });

  // Regression for #5796.
  it('opens another writer’s journal on all of their entries', async () => {
    serve((url) => {
      if (url.pathname === '/api/roster/entries/mine/') return [anna];
      if (url.pathname !== '/api/journals/entries/') return undefined;
      const aboutAnna = url.searchParams.get('about') === '101';
      const row = aboutAnna
        ? journalEntry({ id: 4, author: 102, author_name: 'Bea', about: 101 })
        : journalEntry({ author: Number(url.searchParams.get('author') ?? 101) });
      return { count: 1, next: null, previous: null, results: [row] };
    });
    renderWithProviders(<JournalsPage />, { initialEntries: ['/journals?writer=101'] });
    await userEvent.click(await screen.findByRole('button', { name: /written about/i }));
    await userEvent.click(await screen.findByRole('link', { name: 'Bea' }));

    await waitFor(() => expect(asked).toContain('/api/journals/entries/?author=102&page=1'));
  });
});

describe('story messages', () => {
  const delivery = (id: number, body: string) => ({
    id,
    message: { id, body, category: 'story', sent_at: '2026-04-19T10:00:00Z' },
    delivered_at: '2026-04-19T10:01:00Z',
    acknowledged_at: null,
  });

  // Regression for #5796.
  it('names the row in the Hall for what it counts and links it to the Messages', async () => {
    serve(() => undefined);
    renderWithProviders(<AttentionBand characters={[bea]} />);

    expect(await screen.findByRole('link', { name: 'Story messages' })).toHaveAttribute(
      'href',
      '/characters/2?section=growth#messages'
    );
  });

  // Regression for #5796.
  it('counts the messages of the character that is played', async () => {
    serve((url) => {
      if (url.pathname === '/api/roster/entries/mine/') return [anna, bea];
      if (url.pathname !== '/api/narrative/my-messages/') return undefined;
      const count = url.searchParams.get('character_sheet') === '101' ? 2 : 5;
      return { ...emptyPage(), count };
    });
    renderWithProviders(<UnreadNarrativeBadge />);
    expect(await screen.findByText('2')).toBeInTheDocument();

    play(bea);

    expect(await screen.findByText('5')).toBeInTheDocument();
  });

  // Regression for #5796.
  it('adds the next page below, and holds when its last unread message is read', async () => {
    let read = false;
    serve((url, init) => {
      if (init?.method === 'POST') {
        read = true;
        return {};
      }
      if (url.pathname !== '/api/narrative/my-messages/') return undefined;
      const page = url.searchParams.get('page') ?? '1';
      if (page === '1') {
        const next = read ? null : 'more';
        return { count: read ? 1 : 2, next, previous: null, results: [delivery(1, 'First.')] };
      }
      // As the server answers a page that no longer exists.
      if (read) return new Response('{"detail":"Invalid page."}', { status: 404 });
      return { count: 2, next: null, previous: 'more', results: [delivery(2, 'Second.')] };
    });
    renderWithProviders(<MessagesSection characterId={102} shownVisit={{ current: null }} />);
    await userEvent.click(await screen.findByRole('button', { name: /load more/i }));
    expect(await screen.findByText('Second.')).toBeInTheDocument();
    expect(screen.getByText('First.')).toBeInTheDocument();

    await userEvent.click(screen.getAllByRole('button', { name: /acknowledge/i })[1]);

    await waitFor(() => expect(screen.queryByText('Second.')).not.toBeInTheDocument());
    expect(screen.getByText('First.')).toBeInTheDocument();
    expect(asked.every((path) => !path.includes('my-messages') || path.includes('102'))).toBe(true);
  });
});

describe('mail and boards', () => {
  // Regression for #5796.
  it('shows the server’s reason when a letter is refused', async () => {
    serve((_url, init) =>
      init?.method === 'POST'
        ? new Response('{"subject":["This field may not be blank."]}', { status: 400 })
        : undefined
    );
    renderWithProviders(
      <>
        <ComposeMailForm
          initialRecipientTenureId={5}
          initialRecipientDisplay="Bea"
          fixedSenderTenureId={6}
        />
        <Toaster />
      </>
    );

    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText('subject: This field may not be blank.')).toBeInTheDocument();
  });

  // Regression for #5796.
  it('reads an organization’s board again for the character that is played', async () => {
    serve((url) => (url.pathname === '/api/roster/entries/mine/' ? [anna, bea] : undefined));
    function Board() {
      useBoardForOrgQuery(7);
      return null;
    }
    const boardReads = () => asked.filter((path) => path.startsWith('/api/boards/boards/')).length;
    renderWithProviders(<Board />);
    await waitFor(() => expect(boardReads()).toBe(1));

    play(bea);

    await waitFor(() => expect(boardReads()).toBe(2));
  });
});
